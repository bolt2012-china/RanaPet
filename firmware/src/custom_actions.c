#include "stm32f10x.h"                  // Device header
#include "Servo.h"
#include "Delay.h"
#include "BlueTooth.h"
#include "custom_actions.h"

/*
 * Servo numbering is the same as PetAction.c: 1 = front-left, 2 = front-right,
 * 3 = rear-left, 4 = rear-right.
 *
 * Action_Guitar is modelled on the official Action_Hello (Action_Mode 13):
 * sit on the rear legs (3/4), hold the front-left paw (1) still as the
 * "fretting hand" and sweep the front-right paw (2) back and forth as the
 * "strumming hand" until Action_Mode changes.
 */
void Action_Guitar(void)
{
	Servo_Angle3(20);
	Servo_Angle4(20);
	Delay_ms(150);
	Servo_Angle1(60);
	while(Action_Mode==14)
	{
		if(Action_Mode!=14)break;
		for(int i=20;i<=70;i++)
		{
			if(Action_Mode!=14)break;
			Servo_Angle2(i);
			Delay_ms(SwingDelay);
		}
		for(int i=70;i>20;i--)
		{
			if(Action_Mode!=14)break;
			Servo_Angle2(i);
			Delay_ms(SwingDelay);
		}
		if(Action_Mode!=14)break;
	}
}
