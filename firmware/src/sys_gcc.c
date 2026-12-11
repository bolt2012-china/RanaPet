/**
 * GCC-compatible replacement for keil5/SYSTEM/sys/sys.c
 * (Keil uses ARMCC __asm function syntax that GCC rejects.)
 */
#include "sys.h"

void WFI_SET(void)
{
	__asm volatile("wfi");
}

void INTX_DISABLE(void)
{
	__asm volatile("cpsid i" ::: "memory");
}

void INTX_ENABLE(void)
{
	__asm volatile("cpsie i" ::: "memory");
}

void MSR_MSP(u32 addr)
{
	__asm volatile("msr msp, %0" : : "r"(addr) : );
}
