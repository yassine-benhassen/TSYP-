/**
 * @file cg_config.h
 * @brief Protocol constants shared by the SDM, the car ECU, the Pi tools and the tests.
 *
 * Every timing and limit of the CabinGuard CAN security protocol lives here so that
 * both firmwares and the native tests use exactly the same values.
 */
#ifndef CG_CONFIG_H
#define CG_CONFIG_H

/* CAN identifiers (classic CAN, 11-bit). */
#define CG_ID_CMD         0x0A1u /**< SDM -> ECU, 10 Hz: commanded phase */
#define CG_ID_DETECT      0x0A2u /**< SDM -> ECU, 10 Hz: detection summary */
#define CG_ID_SYNC        0x0A3u /**< SDM -> ECU, 1 Hz: full freshness counter */
#define CG_ID_ECU_STATUS  0x0A4u /**< ECU -> SDM, 10 Hz: vehicle phase and outcome */
#define CG_ID_KEYX_SDM    0x0A5u /**< SDM -> ECU, start-up only: nonce / key confirmation */
#define CG_ID_KEYX_ECU    0x0A6u /**< ECU -> SDM, start-up only: nonce / key confirmation */

#define CG_FRAME_LEN      8u     /**< every CabinGuard frame carries 8 data bytes */
#define CG_KEY_LEN        16u    /**< AES-128 */
#define CG_MAC_LEN        4u     /**< CMAC truncated to 32 bits */
#define CG_NONCE_LEN      7u     /**< 56-bit start-up nonces */

#define CG_FRESH_WINDOW        16u  /**< accept only if 0 < FVc - FVl <= 16 */
#define CG_LEASE_MS            300u /**< command lease and CG_DETECT maximum age */
#define CG_MISSING_REJECTS     3u   /**< three rejections in a row mark the stream missing */
#define CG_MAC_FAIL_LIMIT      8u   /**< 8th MAC failure in an ignition cycle -> SECURITY-DEGRADED */

#define CG_KX_RETRY_MS         200u  /**< resend nonce / confirmation while waiting */
#define CG_KX_TIMEOUT_MS       1500u /**< restart the handshake with a fresh nonce */

#define CG_PERIOD_CMD_MS       100u
#define CG_PERIOD_DETECT_MS    100u
#define CG_PERIOD_SYNC_MS      1000u
#define CG_PERIOD_STATUS_MS    100u

#endif /* CG_CONFIG_H */
