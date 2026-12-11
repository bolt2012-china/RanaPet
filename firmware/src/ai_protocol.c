/*
 * CleverDog AI-Bridge Firmware Protocol & Dual-UART Driver (STM32F103C8T6)
 *
 * - Keeps 100% backwards compatibility with official SU-03T (USART1 @ 9600)
 *   and JDY-23 (USART3 @ 115200) single-byte commands (0x29..0x48).
 * - Adds framed binary AI control protocol (0xAA 0x55 ... CRC8) with
 *   telemetry response (0x55 0xAA ... CRC8) on BOTH USART1 (PA9/PA10 @ 9600)
 *   and USART3 (PB10/PB11 @ 115200); replies go back on the port that sent
 *   the request. Includes smooth multi-servo interpolation, calibration trims
 *   and soft limits, OLED text, TIM4 1ms watchdog, and emergency stop.
 */

#include "stm32f10x.h"
#include "BlueTooth.h"
#include "Delay.h"
#include "Face_Config.h"
#include "OLED.h"
#include "PWM.h"
#include "Servo.h"
#include "ai_protocol.h"
#include "voice_map.h"
#include "custom_faces.h"

/* Globals shared with official Face_Config.c and PetAction.c */
uint16_t Action_Mode = 0;
uint16_t SpeedDelay = 200;
uint16_t SwingDelay = 6;
uint16_t Face_Mode = 0;
uint8_t WeiBa = 0;

/* AI-Bridge state */
static volatile uint32_t g_uptime_ms = 0;
static volatile uint32_t g_last_ai_rx_ms = 0;
static volatile uint16_t g_watchdog_ms = 5000;
static volatile uint8_t g_watchdog_tripped = 0;
static volatile uint8_t g_face_dirty = 0;
static volatile uint8_t g_ctrl_mode = AI_CTRL_ACTION;
static volatile uint8_t g_bridge_ready = 0;
static volatile uint8_t g_in_poll = 0;
/* Pending SU-03T audio trigger byte queued when Bluetooth/AI triggers an action with audio.
 * Sent over USART1 TX as 5-byte frame: AA 55 <cmd_byte> 55 AA inside AI_Bridge_Poll(). */
static volatile uint8_t g_pending_audio_byte = 0;

/* USART3 (BLE) single-byte burst filter:
 * BLE modules such as XLCX-374106 / JDY-23 emit multi-byte ASCII status banners
 * like "CONNECTED\r\n" / "DISCONNECTED\r\n" / "OK+LOST" on connect/disconnect.
 * Those contain ASCII 'C' (0x43 -> Action_Hello) and 'E' (0x45 -> Action_Guitar),
 * which would falsely trigger actions whenever BLE connects or disconnects.
 * Bytes inside a banner arrive ~0.1 ms apart at 115200 bps, whereas a real
 * single-byte legacy command arrives alone (followed by >25 ms of quiet). */
#define U3_BURST_QUIET_MS 25U
static volatile uint8_t g_u3_seen_any = 0;
static volatile uint8_t g_u3_pending_valid = 0;
static volatile uint8_t g_u3_pending_byte = 0;
static volatile uint8_t g_u3_burst_suppressed = 0;
static volatile uint32_t g_u3_last_rx_ms = 0;

/* Current & target logical angles: [fl, fr, rl, rr, tail] */
static uint8_t g_angles[5] = {20, 20, 160, 160, 90};
static int8_t g_cal_trim[5] = {0, 0, 0, 0, 0};
static uint8_t g_cal_min[5] = {10, 10, 10, 10, 15};
static uint8_t g_cal_max[5] = {170, 170, 170, 170, 165};

/* Non-blocking linear interpolation state */
static uint8_t g_interp_active = 0;
static uint32_t g_interp_start_ms = 0;
static uint16_t g_interp_dur_ms = 0;
static uint8_t g_interp_from[5] = {90, 90, 90, 90, 90};
static uint8_t g_interp_to[5] = {90, 90, 90, 90, 90};
static uint32_t g_last_interp_step_ms = 0;

/* Per-UART binary frame parser state (written in ISR, consumed in main loop) */
#define RX_BUF_SIZE (AI_MAX_PAYLOAD + 8U)
typedef struct {
    uint8_t state; /* 0=idle 1=hdr1 2=seq 3=cmd 4=len 5=payload 6=crc */
    uint8_t seq;
    uint8_t cmd;
    uint8_t len;
    uint8_t idx;
    uint8_t payload[AI_MAX_PAYLOAD];
} AiRxParser;

static volatile AiRxParser g_rx1;
static volatile AiRxParser g_rx3;

static USART_TypeDef *volatile g_frame_usart = USART3;
static volatile uint8_t g_frame_seq = 0;
static volatile uint8_t g_frame_cmd = 0;
static volatile uint8_t g_frame_len = 0;
static volatile uint8_t g_frame_payload[AI_MAX_PAYLOAD];
static volatile uint8_t g_frame_crc = 0;
static volatile uint8_t g_frame_ready = 0;
static USART_TypeDef *g_resp_usart = USART3;

static uint8_t ai_crc8(const uint8_t *data, uint8_t len)
{
    uint8_t crc = 0;
    uint8_t i, b;
    for (i = 0; i < len; i++) {
        crc ^= data[i];
        for (b = 0; b < 8; b++) {
            if (crc & 0x80U) {
                crc = (uint8_t)((crc << 1) ^ 0x07U);
            } else {
                crc = (uint8_t)(crc << 1);
            }
        }
    }
    return crc;
}

static void usart_send_byte(USART_TypeDef *usart, uint8_t b)
{
    while (USART_GetFlagStatus(usart, USART_FLAG_TXE) == RESET) {
    }
    USART_SendData(usart, b);
}

static void ai_send_response(uint8_t seq, uint8_t status, const uint8_t *payload, uint8_t len)
{
    uint8_t crc_buf[3 + AI_MAX_PAYLOAD];
    uint8_t i;
    USART_TypeDef *port = g_resp_usart ? g_resp_usart : USART3;
    if (len > AI_MAX_PAYLOAD) {
        len = AI_MAX_PAYLOAD;
    }
    crc_buf[0] = seq;
    crc_buf[1] = status;
    crc_buf[2] = len;
    for (i = 0; i < len; i++) {
        crc_buf[3 + i] = payload[i];
    }
    uint8_t c = ai_crc8(crc_buf, (uint8_t)(3 + len));
    usart_send_byte(port, AI_RESP_HDR0);
    usart_send_byte(port, AI_RESP_HDR1);
    usart_send_byte(port, seq);
    usart_send_byte(port, status);
    usart_send_byte(port, len);
    for (i = 0; i < len; i++) {
        usart_send_byte(port, payload[i]);
    }
    usart_send_byte(port, c);
}

static void ai_write_servo(uint8_t idx, uint8_t logical_angle)
{
    int16_t a = (int16_t)logical_angle;
    if (a < g_cal_min[idx]) a = g_cal_min[idx];
    if (a > g_cal_max[idx]) a = g_cal_max[idx];
    g_angles[idx] = (uint8_t)a;

    int16_t phys = a + (int16_t)g_cal_trim[idx];
    if (phys < 0) phys = 0;
    if (phys > 180) phys = 180;

    switch (idx) {
    case 0: Servo_Angle1((float)phys); break;
    case 1: Servo_Angle2((float)phys); break;
    case 2: Servo_Angle3((float)phys); break;
    case 3: Servo_Angle4((float)phys); break;
    case 4: WServo_Angle((float)phys); break;
    default: break;
    }
}

static uint8_t ai_ccr_to_logical(uint16_t ccr, uint8_t mirrored, int8_t trim)
{
    if (ccr < 450U || ccr > 2550U) {
        return 90U;
    }
    int32_t num = ((int32_t)ccr - 500) * 180 + 1000;
    int32_t deg = num / 2000;
    if (deg < 0) deg = 0;
    if (deg > 180) deg = 180;
    if (mirrored) {
        deg = 180 - deg;
    }
    deg -= (int32_t)trim;
    if (deg < 0) deg = 0;
    if (deg > 180) deg = 180;
    return (uint8_t)deg;
}

static void ai_sync_angles_from_pwm(void)
{
    uint16_t ccrs[5];
    uint8_t i;
    static const uint8_t kMirrored[5] = {0U, 1U, 0U, 1U, 0U};

    ccrs[0] = TIM2->CCR1;
    ccrs[1] = TIM2->CCR2;
    ccrs[2] = TIM2->CCR3;
    ccrs[3] = TIM2->CCR4;
    ccrs[4] = TIM3->CCR1;

    for (i = 0; i < 5U; i++) {
        if (ccrs[i] >= 450U && ccrs[i] <= 2550U) {
            g_angles[i] = ai_ccr_to_logical(ccrs[i], kMirrored[i], g_cal_trim[i]);
        }
    }
}

static void ai_release_all_pwm(void)
{
    PWM_SetCompare1(0);
    PWM_SetCompare2(0);
    PWM_SetCompare3(0);
    PWM_SetCompare4(0);
    PWM_WSetCompare(0);
}

/* Shared legacy single-byte handler (SU-03T USART1 and JDY-23 USART3).
 * Uses auto-generated kVoiceLexiconMap from voice/lexicon.json so custom
 * command bytes compile straight into STM32 firmware without editing C code.
 */
static void ai_show_face_mode(void)
{
    if (Face_Mode <= 6U) {
        Face_Config();
    } else {
        AI_RenderCustomFace(Face_Mode);
    }
}

static void su03t_send_audio_trigger(uint8_t cmd_byte)
{
    /* SU-03T uart_in msgno must not collide with command-word uart echoes
     * (those use the raw action byte). Audio play rows listen on byte|0x80. */
    uint8_t frame[5];
    uint8_t i;
    frame[0] = 0xAAU;
    frame[1] = 0x55U;
    frame[2] = (uint8_t)(cmd_byte | 0x80U);
    frame[3] = 0x55U;
    frame[4] = 0xAAU;
    for (i = 0; i < 5U; i++) {
        while (USART_GetFlagStatus(USART1, USART_FLAG_TXE) == RESET) {
        }
        USART_SendData(USART1, frame[i]);
    }
    while (USART_GetFlagStatus(USART1, USART_FLAG_TC) == RESET) {
    }
}

static uint8_t handle_legacy_byte(uint8_t b, uint8_t trigger_audio)
{
    uint32_t i;
    if (g_ctrl_mode == AI_CTRL_ESTOP) {
        return 0;
    }
    if (b == 0x38U) {
        if (SpeedDelay == 120U) { Face_Mode = 3; g_face_dirty = 1; }
        if (SpeedDelay > 100U) {
            SpeedDelay -= 20U;
        } else {
            Face_Mode = 2;
            g_face_dirty = 1;
            SpeedDelay = 200U;
        }
        return 1;
    }
    if (b == 0x39U) {
        if (SwingDelay == 4U) { Face_Mode = 3; g_face_dirty = 1; }
        if (SwingDelay > 3U) {
            SwingDelay--;
        } else {
            Face_Mode = 4;
            g_face_dirty = 1;
            SwingDelay = 9U;
        }
        return 1;
    }
    for (i = 0; i < (uint32_t)VOICE_LEXICON_COUNT; i++) {
        if (kVoiceLexiconMap[i].byte == b) {
            if (kVoiceLexiconMap[i].toggle_tail) {
                WeiBa = (WeiBa == 0U) ? 1U : 0U;
            }
            Face_Mode = kVoiceLexiconMap[i].face_mode;
            if (kVoiceLexiconMap[i].action_mode != 0xFFFFU) {
                Action_Mode = kVoiceLexiconMap[i].action_mode;
                g_ctrl_mode = AI_CTRL_ACTION;
            }
            if (trigger_audio && kVoiceLexiconMap[i].has_audio) {
                g_pending_audio_byte = b;
            }
            g_face_dirty = 1;
            return 1;
        }
    }
    return 0;
}

/* ---- Touch sensor (PA7) -------------------------------------------------
 * A TTP223 capacitive touch module (OUT, active high) is wired to PA7. On a
 * rising edge the dog shows TOUCH_FACE_MODE for ~2 s and sends TOUCH_FRAME to
 * the SU-03T over USART1; the chip plays the "touched" clip when its
 * serial-receive trigger matches. Without the module PA7 reads low (pull-down)
 * and nothing happens. Only active in AI_CTRL_ACTION so AI/BT direct control
 * is never interrupted.
 */
#if TOUCH_ENABLED
#define TOUCH_FACE_HOLD_MS 2000U

static uint8_t g_touch_prev_level = 0;
static uint8_t g_touch_seen = 0;
static uint32_t g_touch_last_ms = 0;
static uint8_t g_touch_restore_pending = 0;
static uint16_t g_touch_saved_face = 0;
static uint32_t g_touch_restore_ms = 0;

static void touch_sensor_init(void)
{
    GPIO_InitTypeDef gpio;
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA, ENABLE);
    gpio.GPIO_Pin = GPIO_Pin_7;
    gpio.GPIO_Mode = GPIO_Mode_IPD;
    gpio.GPIO_Speed = GPIO_Speed_50MHz;
    GPIO_Init(GPIOA, &gpio);
}

static void touch_send_frame(void)
{
    static const uint8_t frame[TOUCH_FRAME_LEN] = TOUCH_FRAME_BYTES;
    uint32_t i;
    for (i = 0; i < (uint32_t)TOUCH_FRAME_LEN; i++) {
        while (USART_GetFlagStatus(USART1, USART_FLAG_TXE) == RESET) {
        }
        USART_SendData(USART1, frame[i]);
    }
    while (USART_GetFlagStatus(USART1, USART_FLAG_TC) == RESET) {
    }
}

static void touch_sensor_poll(void)
{
    uint32_t now = g_uptime_ms;
    uint8_t level = (GPIO_ReadInputDataBit(GPIOA, GPIO_Pin_7) != Bit_RESET) ? 1U : 0U;

    if (g_touch_restore_pending && (now - g_touch_restore_ms) < 0x80000000UL) {
        g_touch_restore_pending = 0;
        if (Face_Mode == TOUCH_FACE_MODE) {
            Face_Mode = g_touch_saved_face;
            g_face_dirty = 1;
        }
    }

    if (level && !g_touch_prev_level && g_ctrl_mode == AI_CTRL_ACTION &&
        (!g_touch_seen || (now - g_touch_last_ms) >= (uint32_t)TOUCH_COOLDOWN_MS)) {
        g_touch_seen = 1;
        g_touch_last_ms = now;
        if (!g_touch_restore_pending && Face_Mode != TOUCH_FACE_MODE) {
            g_touch_saved_face = Face_Mode;
        }
        g_touch_restore_pending = 1;
        g_touch_restore_ms = now + TOUCH_FACE_HOLD_MS;
        Face_Mode = TOUCH_FACE_MODE;
        g_face_dirty = 1;
        touch_send_frame();
    }
    g_touch_prev_level = level;
}
#else
static void touch_sensor_init(void) {}
static void touch_sensor_poll(void) {}
#endif

static void tim4_tick_init(void)
{
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_TIM4, ENABLE);
    TIM_InternalClockConfig(TIM4);

    TIM_TimeBaseInitTypeDef tb;
    tb.TIM_ClockDivision = TIM_CKD_DIV1;
    tb.TIM_CounterMode = TIM_CounterMode_Up;
    tb.TIM_Prescaler = 72 - 1;   /* 1 MHz */
    tb.TIM_Period = 1000 - 1;    /* 1 kHz = 1 ms tick */
    tb.TIM_RepetitionCounter = 0;
    TIM_TimeBaseInit(TIM4, &tb);

    TIM_ITConfig(TIM4, TIM_IT_Update, ENABLE);

    NVIC_InitTypeDef nvic;
    nvic.NVIC_IRQChannel = TIM4_IRQn;
    nvic.NVIC_IRQChannelCmd = ENABLE;
    nvic.NVIC_IRQChannelPreemptionPriority = 3;
    nvic.NVIC_IRQChannelSubPriority = 1;
    NVIC_Init(&nvic);

    TIM_Cmd(TIM4, ENABLE);
}

void BlueTooth_Init(void)
{
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA, ENABLE);
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_USART1, ENABLE);
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOB, ENABLE);
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_USART3, ENABLE);

    GPIO_InitTypeDef gpio;
    /* USART1: SU-03T voice (PA9 TX / PA10 RX) */
    gpio.GPIO_Mode = GPIO_Mode_AF_PP;
    gpio.GPIO_Pin = GPIO_Pin_9;
    gpio.GPIO_Speed = GPIO_Speed_50MHz;
    GPIO_Init(GPIOA, &gpio);
    gpio.GPIO_Mode = GPIO_Mode_IPU;
    gpio.GPIO_Pin = GPIO_Pin_10;
    GPIO_Init(GPIOA, &gpio);

    /* USART3: JDY-23 / AI Bridge (PB10 TX / PB11 RX) */
    gpio.GPIO_Mode = GPIO_Mode_AF_PP;
    gpio.GPIO_Pin = GPIO_Pin_10;
    GPIO_Init(GPIOB, &gpio);
    gpio.GPIO_Mode = GPIO_Mode_IPU;
    gpio.GPIO_Pin = GPIO_Pin_11;
    GPIO_Init(GPIOB, &gpio);

    USART_InitTypeDef usart;
    usart.USART_BaudRate = 9600;
    usart.USART_HardwareFlowControl = USART_HardwareFlowControl_None;
    usart.USART_Mode = USART_Mode_Rx | USART_Mode_Tx;
    usart.USART_Parity = USART_Parity_No;
    usart.USART_StopBits = USART_StopBits_1;
    usart.USART_WordLength = USART_WordLength_8b;
    USART_Init(USART1, &usart);
    USART_ITConfig(USART1, USART_IT_RXNE, ENABLE);

    usart.USART_BaudRate = 115200;
    USART_Init(USART3, &usart);
    USART_ITConfig(USART3, USART_IT_RXNE, ENABLE);

    NVIC_PriorityGroupConfig(NVIC_PriorityGroup_2);

    NVIC_InitTypeDef nvic;
    nvic.NVIC_IRQChannel = USART1_IRQn;
    nvic.NVIC_IRQChannelCmd = ENABLE;
    nvic.NVIC_IRQChannelPreemptionPriority = 1;
    nvic.NVIC_IRQChannelSubPriority = 1;
    NVIC_Init(&nvic);

    nvic.NVIC_IRQChannel = USART3_IRQn;
    nvic.NVIC_IRQChannelPreemptionPriority = 1;
    nvic.NVIC_IRQChannelSubPriority = 0;
    NVIC_Init(&nvic);

    USART_Cmd(USART1, ENABLE);
    USART_Cmd(USART3, ENABLE);
}

void AI_Bridge_Init(void)
{
    BlueTooth_Init();
    touch_sensor_init();
    tim4_tick_init();
    g_bridge_ready = 1U;
}

/*
 * Cooperative Delay implementation replacing HardWare/Delay.c in AI-Bridge builds.
 * Keeps exact 72 MHz SysTick timing for OLED/servo boot while polling AI_Bridge_Poll()
 * every 1 ms so continuous PetAction while-loops never block AI telemetry or ESTOP.
 */
void Delay_us(uint32_t xus)
{
    if (xus == 0U) {
        return;
    }
    SysTick->LOAD = 72U * xus;
    SysTick->VAL = 0x00U;
    SysTick->CTRL = 0x00000005U;
    while (!(SysTick->CTRL & 0x00010000U)) {
    }
    SysTick->CTRL = 0x00000004U;
}

void Delay_ms(uint32_t xms)
{
    uint16_t start_action = Action_Mode;
    uint8_t start_ctrl = g_ctrl_mode;
    while (xms--) {
        Delay_us(1000U);
        if (g_bridge_ready && !g_in_poll) {
            AI_Bridge_Poll();
            if (Action_Mode != start_action || g_ctrl_mode != start_ctrl) {
                return;
            }
        }
    }
}

void Delay_s(uint32_t xs)
{
    while (xs--) {
        Delay_ms(1000U);
    }
}

uint32_t AI_Bridge_UptimeMs(void)
{
    return g_uptime_ms;
}

uint8_t AI_Bridge_IsDirectOrEstop(void)
{
    return (g_ctrl_mode != AI_CTRL_ACTION) ? 1U : 0U;
}

void TIM4_IRQHandler(void)
{
    if (TIM_GetITStatus(TIM4, TIM_IT_Update) == SET) {
        g_uptime_ms++;
        if (g_ctrl_mode == AI_CTRL_DIRECT && g_watchdog_ms > 0) {
            if ((g_uptime_ms - g_last_ai_rx_ms) >= (uint32_t)g_watchdog_ms) {
                g_watchdog_tripped = 1;
            }
        }
        TIM_ClearITPendingBit(TIM4, TIM_IT_Update);
    }
}

static void u3_legacy_rx_byte(uint8_t b)
{
    uint32_t now = g_uptime_ms;
    uint8_t in_burst = (g_u3_seen_any && ((now - g_u3_last_rx_ms) <= (uint32_t)U3_BURST_QUIET_MS)) ? 1U : 0U;

    /* Ignore trailing CR/LF when not already suppressing an ASCII banner, so a
     * single command byte sent with newline (e.g. "0\r\n") still works. */
    if (b == 0x0DU || b == 0x0AU) {
        if (g_u3_burst_suppressed && in_burst) {
            g_u3_last_rx_ms = now;
        }
        return;
    }

    if (in_burst) {
        /* 2nd+ byte within 25 ms -> multi-byte BLE banner (e.g. DISCONNECTED); drop all */
        g_u3_pending_valid = 0U;
        g_u3_burst_suppressed = 1U;
        g_u3_last_rx_ms = now;
        return;
    }

    g_u3_seen_any = 1U;
    g_u3_burst_suppressed = 0U;
    g_u3_pending_byte = b;
    g_u3_pending_valid = 1U;
    g_u3_last_rx_ms = now;
}

static void u3_legacy_poll(void)
{
    uint8_t fire = 0U;
    uint8_t cmd = 0U;

    __disable_irq();
    if (g_u3_pending_valid && !g_u3_burst_suppressed &&
        (g_uptime_ms - g_u3_last_rx_ms) >= (uint32_t)U3_BURST_QUIET_MS) {
        cmd = g_u3_pending_byte;
        g_u3_pending_valid = 0U;
        fire = 1U;
    }
    __enable_irq();

    if (fire) {
        handle_legacy_byte(cmd, 1U);
    }
}

static void ai_rx_feed(USART_TypeDef *usart, volatile AiRxParser *p, uint8_t b)
{
    uint8_t i;
    switch (p->state) {
    case 0:
        if (b == AI_REQ_HDR0) {
            p->state = 1;
        } else if (usart == USART3) {
            /* Legacy BLE byte: run through burst filter to drop CONNECTED/DISCONNECTED banners */
            u3_legacy_rx_byte(b);
        } else {
            /* Legacy SU-03T voice byte (USART1): execute immediately, no audio echo */
            handle_legacy_byte(b, 0U);
        }
        break;
    case 1:
        if (b == AI_REQ_HDR1) {
            p->state = 2;
        } else {
            p->state = 0;
            if (usart == USART3) {
                u3_legacy_rx_byte(b);
            } else {
                handle_legacy_byte(b, 0U);
            }
        }
        break;
    case 2:
        p->seq = b;
        p->state = 3;
        break;
    case 3:
        p->cmd = b;
        p->state = 4;
        break;
    case 4:
        if (b > AI_MAX_PAYLOAD) {
            p->state = 0;
        } else {
            p->len = b;
            p->idx = 0;
            p->state = (b == 0) ? 6 : 5;
        }
        break;
    case 5:
        p->payload[p->idx++] = b;
        if (p->idx >= p->len) {
            p->state = 6;
        }
        break;
    case 6:
        p->state = 0;
        if (!g_frame_ready) {
            g_frame_usart = usart;
            g_frame_seq = p->seq;
            g_frame_cmd = p->cmd;
            g_frame_len = p->len;
            for (i = 0; i < p->len; i++) {
                g_frame_payload[i] = p->payload[i];
            }
            g_frame_crc = b;
            g_frame_ready = 1;
        }
        break;
    default:
        p->state = 0;
        break;
    }
}

void USART1_IRQHandler(void)
{
    if (USART_GetITStatus(USART1, USART_IT_RXNE) == SET) {
        uint8_t b = (uint8_t)USART_ReceiveData(USART1);
        USART_ClearITPendingBit(USART1, USART_IT_RXNE);
        ai_rx_feed(USART1, &g_rx1, b);
    }
}

void USART3_IRQHandler(void)
{
    if (USART_GetITStatus(USART3, USART_IT_RXNE) == SET) {
        uint8_t b = (uint8_t)USART_ReceiveData(USART3);
        USART_ClearITPendingBit(USART3, USART_IT_RXNE);
        ai_rx_feed(USART3, &g_rx3, b);
    }
}

static void process_ai_frame(void)
{
    uint8_t seq = g_frame_seq;
    uint8_t cmd = g_frame_cmd;
    uint8_t len = g_frame_len;
    uint8_t rx_crc = g_frame_crc;
    uint8_t payload[AI_MAX_PAYLOAD];
    uint8_t crc_buf[3 + AI_MAX_PAYLOAD];
    uint8_t i;

    g_resp_usart = g_frame_usart;
    for (i = 0; i < len; i++) {
        payload[i] = g_frame_payload[i];
    }
    g_frame_ready = 0;

    crc_buf[0] = seq;
    crc_buf[1] = cmd;
    crc_buf[2] = len;
    for (i = 0; i < len; i++) {
        crc_buf[3 + i] = payload[i];
    }
    if (ai_crc8(crc_buf, (uint8_t)(3 + len)) != rx_crc) {
        ai_send_response(seq, AI_STATUS_ERR_CRC, 0, 0);
        return;
    }

    g_last_ai_rx_ms = g_uptime_ms;
    g_watchdog_tripped = 0;

    switch (cmd) {
    case AI_CMD_PING: {
        uint8_t resp[2] = {AI_PROTO_VERSION, 0x3FU};
        ai_send_response(seq, AI_STATUS_OK, resp, 2);
        return;
    }
    case AI_CMD_GET_STATE: {
        uint8_t st[18];
        uint32_t up = g_uptime_ms;
        uint16_t wd_rem = 0;
        if (g_ctrl_mode == AI_CTRL_ACTION) {
            ai_sync_angles_from_pwm();
        }
        if (g_watchdog_ms > 0) {
            uint32_t elapsed = up - g_last_ai_rx_ms;
            wd_rem = (elapsed >= g_watchdog_ms) ? 0U : (uint16_t)(g_watchdog_ms - elapsed);
        }
        st[0] = g_ctrl_mode;
        st[1] = (uint8_t)(Action_Mode & 0xFFU);
        st[2] = (uint8_t)(Face_Mode & 0xFFU);
        st[3] = g_angles[0];
        st[4] = g_angles[1];
        st[5] = g_angles[2];
        st[6] = g_angles[3];
        st[7] = g_angles[4];
        st[8] = (uint8_t)(SpeedDelay & 0xFFU);
        st[9] = (uint8_t)((SpeedDelay >> 8) & 0xFFU);
        st[10] = (uint8_t)(SwingDelay & 0xFFU);
        st[11] = WeiBa;
        st[12] = (uint8_t)(wd_rem & 0xFFU);
        st[13] = (uint8_t)((wd_rem >> 8) & 0xFFU);
        st[14] = (uint8_t)(up & 0xFFU);
        st[15] = (uint8_t)((up >> 8) & 0xFFU);
        st[16] = (uint8_t)((up >> 16) & 0xFFU);
        st[17] = (uint8_t)((up >> 24) & 0xFFU);
        ai_send_response(seq, AI_STATUS_OK, st, 18);
        return;
    }
    case AI_CMD_ESTOP: {
        g_ctrl_mode = AI_CTRL_ESTOP;
        g_interp_active = 0;
        Action_Mode = AI_ACTION_MODE_DIRECT;
        if (len >= 1 && payload[0] != 0) {
            ai_release_all_pwm();
        }
        OLED_Clear();
        OLED_ShowString(36, 24, "ESTOP", OLED_8X16);
        OLED_Update();
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    case AI_CMD_RESUME: {
        g_ctrl_mode = AI_CTRL_ACTION;
        g_interp_active = 0;
        Action_Mode = 2; /* safe upright */
        Face_Mode = 5;
        g_face_dirty = 1;
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    case AI_CMD_WATCHDOG_CFG: {
        if (len != 2) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        g_watchdog_ms = (uint16_t)(payload[0] | ((uint16_t)payload[1] << 8));
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    case AI_CMD_SET_CALIBRATION: {
        if (len != 15) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        for (i = 0; i < 5; i++) {
            int8_t tr = (int8_t)payload[i];
            uint8_t lo = payload[5 + i];
            uint8_t hi = payload[10 + i];
            if (tr < -30 || tr > 30 || lo >= hi || hi > 180) {
                ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
                return;
            }
        }
        for (i = 0; i < 5; i++) {
            g_cal_trim[i] = (int8_t)payload[i];
            g_cal_min[i] = payload[5 + i];
            g_cal_max[i] = payload[10 + i];
        }
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    default:
        break;
    }

    if (g_ctrl_mode == AI_CTRL_ESTOP) {
        ai_send_response(seq, AI_STATUS_ERR_ESTOP, 0, 0);
        return;
    }

    switch (cmd) {
    case AI_CMD_EXEC_ACTION: {
        if (len != 1 || !handle_legacy_byte(payload[0], 1U)) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        g_interp_active = 0;
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    case AI_CMD_SET_SERVOS: {
        if (len != 8) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        uint8_t mask = payload[0];
        uint16_t dur = (uint16_t)(payload[6] | ((uint16_t)payload[7] << 8));
        for (i = 0; i < 5; i++) {
            if (mask & (1U << i)) {
                uint8_t a = payload[1 + i];
                if (a < g_cal_min[i] || a > g_cal_max[i]) {
                    ai_send_response(seq, AI_STATUS_ERR_LIMIT, 0, 0);
                    return;
                }
            }
        }
        if (g_ctrl_mode == AI_CTRL_ACTION) {
            ai_sync_angles_from_pwm();
        }
        g_ctrl_mode = AI_CTRL_DIRECT;
        Action_Mode = AI_ACTION_MODE_DIRECT;
        if (dur == 0) {
            g_interp_active = 0;
            for (i = 0; i < 5; i++) {
                if (mask & (1U << i)) {
                    ai_write_servo(i, payload[1 + i]);
                }
            }
        } else {
            for (i = 0; i < 5; i++) {
                g_interp_from[i] = g_angles[i];
                g_interp_to[i] = (mask & (1U << i)) ? payload[1 + i] : g_angles[i];
            }
            g_interp_start_ms = g_uptime_ms;
            g_interp_dur_ms = dur;
            g_last_interp_step_ms = g_uptime_ms;
            g_interp_active = 1;
        }
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    case AI_CMD_SET_FACE: {
        if (len != 1 || (payload[0] > 6U && !AI_HasCustomFace(payload[0]))) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        Face_Mode = payload[0];
        g_face_dirty = 1;
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    case AI_CMD_OLED_TEXT: {
        if (len < 5) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        uint8_t x = payload[0];
        uint8_t y = payload[1];
        uint8_t font = (payload[2] == 6) ? OLED_6X8 : OLED_8X16;
        uint8_t clear = payload[3];
        uint8_t tlen = payload[4];
        if (len != (uint8_t)(5 + tlen)) {
            ai_send_response(seq, AI_STATUS_ERR_ARG, 0, 0);
            return;
        }
        char text_buf[AI_MAX_PAYLOAD];
        for (i = 0; i < tlen; i++) {
            text_buf[i] = (char)payload[5 + i];
        }
        text_buf[tlen] = '\0';
        if (clear) {
            OLED_Clear();
        }
        OLED_ShowString((int16_t)x, (int16_t)y, text_buf, font);
        OLED_Update();
        ai_send_response(seq, AI_STATUS_OK, 0, 0);
        return;
    }
    default:
        ai_send_response(seq, AI_STATUS_ERR_CMD, 0, 0);
        return;
    }
}

void AI_Bridge_Poll(void)
{
    uint8_t i;

    if (g_in_poll) {
        return;
    }
    g_in_poll = 1U;

    if (g_frame_ready) {
        process_ai_frame();
    }

    u3_legacy_poll();

    if (g_watchdog_tripped && g_ctrl_mode == AI_CTRL_DIRECT) {
        g_watchdog_tripped = 0;
        g_interp_active = 0;
        g_ctrl_mode = AI_CTRL_ACTION;
        Action_Mode = 2; /* Safe neutral stand */
        Face_Mode = 5;
        g_face_dirty = 1;
        for (i = 0; i < 5; i++) {
            ai_write_servo(i, 90);
        }
    }

    if (g_pending_audio_byte != 0U) {
        uint8_t audio_cmd = g_pending_audio_byte;
        g_pending_audio_byte = 0U;
        su03t_send_audio_trigger(audio_cmd);
    }

    touch_sensor_poll();

    if (g_face_dirty) {
        g_face_dirty = 0;
        ai_show_face_mode();
    }

    if (g_interp_active && g_ctrl_mode == AI_CTRL_DIRECT) {
        uint32_t now = g_uptime_ms;
        if ((now - g_last_interp_step_ms) >= 10U) {
            g_last_interp_step_ms = now;
            uint32_t elapsed = now - g_interp_start_ms;
            if (elapsed >= (uint32_t)g_interp_dur_ms) {
                for (i = 0; i < 5; i++) {
                    ai_write_servo(i, g_interp_to[i]);
                }
                g_interp_active = 0;
            } else {
                for (i = 0; i < 5; i++) {
                    int32_t diff = (int32_t)g_interp_to[i] - (int32_t)g_interp_from[i];
                    int32_t cur = (int32_t)g_interp_from[i] + (diff * (int32_t)elapsed) / (int32_t)g_interp_dur_ms;
                    ai_write_servo(i, (uint8_t)cur);
                }
            }
        }
    }

    g_in_poll = 0U;
}
