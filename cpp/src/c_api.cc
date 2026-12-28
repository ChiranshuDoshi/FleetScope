#include "fleetscope/c_api.h"

#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "fleetscope/injectors.h"

namespace fs = fleetscope;

struct fs_rig {
  std::vector<fs::MotorOverheatInjector> thermal;
  std::vector<fs::EncoderDropoutInjector> encoder;
  std::vector<fs::ControllerInstabilityInjector> feedback;
};

namespace {
thread_local std::string last_error;
}

extern "C" {

const char* fs_last_error(void) { return last_error.c_str(); }

fs_rig* fs_rig_create(int32_t joints, const double* resistance, const double* thermal_resistance,
                      const double* heat_capacity, double ambient_c, const double* initial_temp_c,
                      const fs_fault* faults, int32_t fault_count, uint64_t seed) {
  try {
    if (joints <= 0) throw std::invalid_argument("joints must be positive");
    std::vector<fs::FaultWindow> windows[3];
    for (auto& w : windows) w.resize(static_cast<size_t>(joints));
    for (int32_t i = 0; i < fault_count; ++i) {
      const fs_fault& f = faults[i];
      if (f.kind < 0 || f.kind > 2) throw std::invalid_argument("unknown fault kind");
      if (f.joint < 0 || f.joint >= joints) throw std::invalid_argument("joint out of range");
      fs::FaultWindow& slot = windows[f.kind][static_cast<size_t>(f.joint)];
      if (slot.severity > 0) throw std::invalid_argument("duplicate fault on one joint");
      slot = {f.start_s, f.end_s, f.severity};
    }
    auto rig = std::make_unique<fs_rig>();
    for (int32_t j = 0; j < joints; ++j) {
      const auto k = static_cast<size_t>(j);
      rig->thermal.emplace_back(
          fs::ThermalParams{resistance[j], thermal_resistance[j], heat_capacity[j], ambient_c},
          initial_temp_c[j], windows[FS_OVERHEAT][k]);
      rig->encoder.emplace_back(windows[FS_ENCODER_DROPOUT][k], seed + k);
      rig->feedback.emplace_back(windows[FS_INSTABILITY][k]);
    }
    return rig.release();
  } catch (const std::exception& e) {
    last_error = e.what();
    return nullptr;
  }
}

void fs_rig_destroy(fs_rig* rig) { delete rig; }

void fs_rig_encoder(fs_rig* rig, double t, double dt, const double* in, double* out) {
  for (size_t j = 0; j < rig->encoder.size(); ++j) out[j] = rig->encoder[j].Apply(t, in[j], dt);
}

void fs_rig_feedback(fs_rig* rig, double t, const double* in, double* out) {
  for (size_t j = 0; j < rig->feedback.size(); ++j) out[j] = rig->feedback[j].Apply(t, in[j]);
}

void fs_rig_thermal(fs_rig* rig, double t, double dt, const double* current_a, double* temp_c) {
  for (size_t j = 0; j < rig->thermal.size(); ++j) {
    temp_c[j] = rig->thermal[j].Step(t, current_a[j], dt);
  }
}

}  // extern "C"
