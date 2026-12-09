/**
 * @file cg_ffi.h
 * @brief Helpers for foreign-function bindings (Python ctypes).
 */
#ifndef CG_FFI_H
#define CG_FFI_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

enum {
    CG_FFI_CMAC_KEY = 0,
    CG_FFI_RX,
    CG_FFI_CMD,
    CG_FFI_DETECT,
    CG_FFI_STATUS,
    CG_FFI_HL_SENSOR,
    CG_FFI_HL_STATUS,
    CG_FFI_HL_PROPOSAL,
    CG_FFI_HL_DEC
};

/** sizeof() of a library struct, so a binding can check its mirror layout. */
size_t cg_ffi_sizeof(int which);

#ifdef __cplusplus
}
#endif
#endif /* CG_FFI_H */
