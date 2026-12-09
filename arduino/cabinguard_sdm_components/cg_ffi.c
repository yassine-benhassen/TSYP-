/**
 * @file cg_ffi.c
 * @brief Struct sizes for foreign-function bindings (the Python ctypes wrapper checks them).
 */
#include "cg_ffi.h"

#include "cabinguard.h"

size_t cg_ffi_sizeof(int which)
{
    switch (which) {
    case CG_FFI_CMAC_KEY: return sizeof(cg_cmac_key_t);
    case CG_FFI_RX: return sizeof(cg_rx_t);
    case CG_FFI_CMD: return sizeof(cg_cmd_t);
    case CG_FFI_DETECT: return sizeof(cg_detect_t);
    case CG_FFI_STATUS: return sizeof(cg_ecu_status_t);
    case CG_FFI_HL_SENSOR: return sizeof(cg_hl_sensor_t);
    case CG_FFI_HL_STATUS: return sizeof(cg_hl_status_t);
    case CG_FFI_HL_PROPOSAL: return sizeof(cg_hl_proposal_t);
    case CG_FFI_HL_DEC: return sizeof(cg_hl_dec_t);
    default: return 0;
    }
}
