// C ABI over a rig of joints, so Python makes one call per servo tick.
#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct fs_rig fs_rig;

enum fs_fault_kind { FS_OVERHEAT = 0, FS_ENCODER_DROPOUT = 1, FS_INSTABILITY = 2 };

typedef struct {
  int32_t kind;
  int32_t joint;
  double start_s;
  double end_s;
  double severity;
} fs_fault;

// At most one fault of each kind per joint. Returns NULL on invalid input;
// fs_last_error() then says why.
fs_rig* fs_rig_create(int32_t joints, const double* resistance, const double* thermal_resistance,
                      const double* heat_capacity, double ambient_c, const double* initial_temp_c,
                      const fs_fault* faults, int32_t fault_count, uint64_t seed);
void fs_rig_destroy(fs_rig* rig);
const char* fs_last_error(void);

// All arrays hold one value per joint; `in` and `out` may alias.
void fs_rig_encoder(fs_rig* rig, double t, double dt, const double* in, double* out);
void fs_rig_feedback(fs_rig* rig, double t, const double* in, double* out);
void fs_rig_thermal(fs_rig* rig, double t, double dt, const double* current_a, double* temp_c);

#ifdef __cplusplus
}
#endif
