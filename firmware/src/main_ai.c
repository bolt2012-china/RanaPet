#include "stm32f10x.h"
#include "Delay.h"
#include "OLED.h"
#include "BlueTooth.h"
#include "Servo.h"
#include "PetAction.h"
#include "custom_actions.h"
#include "Face_Config.h"
#include "ai_protocol.h"

int main(void)
{
    Servo_Init();
    OLED_Init();
    AI_Bridge_Init();

    OLED_ShowImage(0, 0, 128, 64, Face_sleep);
    OLED_Update();

    while (1) {
        AI_Bridge_Poll();
        if (AI_Bridge_IsDirectOrEstop()) {
            continue;
        }

        if (Action_Mode == 0) { Action_relaxed_getdowm(); WServo_Angle(90); }
        else if (Action_Mode == 1) { Action_sit(); }
        else if (Action_Mode == 2) { Action_upright(); }
        else if (Action_Mode == 3) { Action_getdowm(); }
        else if (Action_Mode == 4) { Action_advance(); }
        else if (Action_Mode == 5) { Action_back(); }
        else if (Action_Mode == 6) { Action_Lrotation(); }
        else if (Action_Mode == 7) { Action_Rrotation(); }
        else if (Action_Mode == 8) { Action_Swing(); }
        else if (Action_Mode == 9) { Action_SwingTail(); }
        else if (Action_Mode == 10) { Action_JumpU(); }
        else if (Action_Mode == 11) { Action_JumpD(); }
        else if (Action_Mode == 12) { Action_upright2(); }
        else if (Action_Mode == 13) { Action_Hello(); }
        else if (Action_Mode == 14) { Action_Guitar(); }
    }
}
