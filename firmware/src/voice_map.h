#ifndef __VOICE_MAP_H
#define __VOICE_MAP_H

#include <stdint.h>

/* Auto-generated from voice/lexicon.json by voice/gen_firmware_table.py.
 * Do not edit manually; re-run: python voice/gen_firmware_table.py
 */

typedef struct {
    uint8_t byte;
    uint16_t action_mode;
    uint16_t face_mode;
    uint8_t toggle_tail;
    uint8_t has_audio;
} VoiceLexiconEntry_t;

static const VoiceLexiconEntry_t kVoiceLexiconMap[] = {
    { 0x29U, 0x0000U, 0U, 0U, 1U }, /* id=1 */
    { 0x30U, 0x0001U, 1U, 0U, 0U }, /* id=2 */
    { 0x31U, 0x0002U, 5U, 0U, 0U }, /* id=3 */
    { 0x32U, 0x0003U, 7U, 0U, 1U }, /* id=4 */
    { 0x33U, 0x0004U, 2U, 0U, 1U }, /* id=5 */
    { 0x34U, 0x0005U, 8U, 0U, 1U }, /* id=6 */
    { 0x35U, 0x0006U, 2U, 0U, 0U }, /* official */
    { 0x36U, 0x0007U, 2U, 0U, 0U }, /* official */
    { 0x37U, 0x0008U, 9U, 0U, 1U }, /* id=9 */
    { 0x40U, 0x0009U, 10U, 1U, 0U }, /* id=12 */
    { 0x41U, 0x000AU, 2U, 0U, 0U }, /* official */
    { 0x42U, 0x000BU, 2U, 0U, 0U }, /* official */
    { 0x43U, 0x000DU, 6U, 0U, 1U }, /* id=15 */
    { 0x47U, 0xFFFFU, 13U, 0U, 1U }, /* id=16 */
    { 0x46U, 0x0002U, 11U, 0U, 1U }, /* id=17 */
    { 0x45U, 0x000EU, 12U, 0U, 1U }, /* id=18 */
    { 0x48U, 0xFFFFU, 14U, 0U, 1U }, /* id=19 */
};

#define VOICE_LEXICON_COUNT (sizeof(kVoiceLexiconMap) / sizeof(kVoiceLexiconMap[0]))

/* Touch sensor on PA7 (TTP223 OUT, active high). STM32 plays the face and
 * sends this frame to the SU-03T over USART1; configure the matching
 * serial-receive trigger on smartpi.cn (see docs/ SU03T guide, touch section). */
#define TOUCH_ENABLED 1
#define TOUCH_FACE_MODE 4U
#define TOUCH_COOLDOWN_MS 1500U
#define TOUCH_FRAME_LEN 5U
#define TOUCH_FRAME_BYTES { 0xAAU, 0x55U, 0x81U, 0x55U, 0xAAU }

#endif
