#include "fleetscope/injectors.h"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace fleetscope {
namespace {

FaultWindow Checked(FaultWindow w) {
  if (!(w.severity >= 0.0 && w.severity <= 1.0)) {
    throw std::invalid_argument("severity must be in [0, 1]");
  }
  if (!(w.end_s >= w.start_s)) throw std::invalid_argument("fault window ends before it starts");
  return w;
}

}  // namespace

MotorOverheatInjector::MotorOverheatInjector(ThermalParams params, double initial_temp_c,
                                             FaultWindow window)
    : params_(params), window_(Checked(window)), temp_c_(initial_temp_c) {
  if (!(params.resistance_ohm > 0 && params.thermal_resistance_k_per_w > 0 &&
        params.heat_capacity_j_per_k > 0)) {
    throw std::invalid_argument("thermal parameters must be positive");
  }
}

double MotorOverheatInjector::Step(double t, double current_a, double dt) {
  double fault_heat = 0.0;
  double cooling = 1.0 / params_.thermal_resistance_k_per_w;
  if (window_.Active(t)) {
    const double ramp = std::min(1.0, (t - window_.start_s) / kRampS) * window_.severity;
    fault_heat = ramp * kMaxFaultHeatW;
    cooling *= 1.0 - ramp * kMaxCoolingLoss;
  }
  const double power = params_.resistance_ohm * current_a * current_a + fault_heat -
                       cooling * (temp_c_ - params_.ambient_c);
  temp_c_ += dt * power / params_.heat_capacity_j_per_k;
  return temp_c_;
}

EncoderDropoutInjector::EncoderDropoutInjector(FaultWindow window, std::uint64_t seed)
    : window_(Checked(window)), rng_(seed) {}

// Built from raw bits: std:: distributions differ between standard libraries,
// and a seed should give the same fault on every platform.
double EncoderDropoutInjector::Uniform() {
  return static_cast<double>(rng_() >> 11) * 0x1.0p-53;
}

double EncoderDropoutInjector::Apply(double t, double reading, double dt) {
  if (in_burst_ && t < burst_end_s_) return held_;
  in_burst_ = false;
  if (window_.Active(t) && Uniform() < window_.severity * kMaxBurstRateHz * dt) {
    const double mean = window_.severity * kMaxMeanBurstS;
    const double length = kMinBurstS - mean * std::log(1.0 - Uniform());
    burst_end_s_ = std::min(t + length, window_.end_s);
    in_burst_ = true;
  }
  // The first burst tick still carries a good value; later ticks repeat it.
  held_ = reading;
  return reading;
}

ControllerInstabilityInjector::ControllerInstabilityInjector(FaultWindow window)
    : window_(Checked(window)),
      delay_ticks_(static_cast<int>(std::lround(window.severity * kMaxDelayTicks))),
      gain_(1.0 + window.severity * kMaxExtraGain),
      history_(static_cast<std::size_t>(delay_ticks_) + 1, 0.0) {}

double ControllerInstabilityInjector::Apply(double t, double feedback_torque) {
  history_[head_] = feedback_torque;
  head_ = (head_ + 1) % history_.size();  // Now points at the oldest sample.
  return window_.Active(t) ? gain_ * history_[head_] : feedback_torque;
}

}  // namespace fleetscope
