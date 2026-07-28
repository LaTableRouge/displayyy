/*
 * Reference main for Waveshare Power Management HAT (B) — Step C.
 *
 * Copy into ~/Power-Management-HAT-B/Power_Management_HAT.c
 * (replace the existing main() and includes at the top).
 *
 * Requires only Period_Time.c in examples/ (rename Button_Ctr.c and Cycle.c to .off).
 * See hat/README.md and the root README (Step C).
 */
#include "DEV_Config.h"
#include "examples.h"

int main(void) {
    Period_Time_Init();
    MP28167_Default_Config();

    while (true) {
        Period_Time_Loop();
        Power_Ctrl_By_Button();
    }

    return 0;
}
