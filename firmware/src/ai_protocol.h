#ifndef __AI_PROTOCOL_H
#define __AI_PROTOCOL_H

#include <stdint.h>

#define AI_PROTO_VERSION    1U
#define AI_REQ_HDR0         0xAAU
#define AI_REQ_HDR1         0x55U
#define AI_RESP_HDR0        0x55U
#define AI_RESP_HDR1        0xAAU
#define AI_MAX_PAYLOAD      48U

/* Special Action_Mode value that cleanly breaks out of official PetAction loops */
#define AI_ACTION_MODE_DIRECT 250U

typedef enum {
    AI_CMD_PING            = 0x01,
    AI_CMD_GET_STATE       = 0x02,
    AI_CMD_EXEC_ACTION     = 0x03,
    AI_CMD_SET_SERVOS      = 0x04,
    AI_CMD_SET_FACE        = 0x05,
    AI_CMD_OLED_TEXT       = 0x06,
    AI_CMD_SET_CALIBRATION = 0x07,
    AI_CMD_WATCHDOG_CFG    = 0x08,
    AI_CMD_ESTOP           = 0x09,
    AI_CMD_RESUME          = 0x0A
} AI_Cmd_t;

typedef enum {
    AI_STATUS_OK        = 0x00,
    AI_STATUS_ERR_CRC   = 0x01,
    AI_STATUS_ERR_CMD   = 0x02,
    AI_STATUS_ERR_ARG   = 0x03,
    AI_STATUS_ERR_ESTOP = 0x04,
    AI_STATUS_ERR_LIMIT = 0x05
} AI_Status_t;

typedef enum {
    AI_CTRL_ACTION = 0,
    AI_CTRL_DIRECT = 1,
    AI_CTRL_ESTOP  = 2
} AI_CtrlMode_t;

void AI_Bridge_Init(void);
void AI_Bridge_Poll(void);
uint8_t AI_Bridge_IsDirectOrEstop(void);
uint32_t AI_Bridge_UptimeMs(void);

#endif
