// Fault injectors that sit inside the 500 Hz servo loop.
//
// Each injector is a pass-through outside its fault window, so a healthy run
// and the healthy part of a faulty run go through the same code path.
#pragma once

#include <cstdint>
#include <random>
#include <vector>

namespace fleetscope {

struct FaultWindow {
  double start_s = 0.0;
  double end_s = 0.0;
  double severity = 0.0;  // 0 = no effect, 1 = worst case.

  bool Active(double t) const { return severity > 0.0 && t >= start_s && t < end_s; }
};

// First-order winding model: C dT/dt = R i^2 + P_fault - (T - T_ambient) / Rth.
// The fault adds bearing-drag heat and blocks part of the cooling path.
struct ThermalParams {
  double resistance_ohm = 0.1;
  double thermal_resistance_k_per_w = 3.0;
  double heat_capacity_j_per_k = 5.0;
  double ambient_c = 25.0;
};

class MotorOverheatInjector {
 public:
  static constexpr double kMaxFaultHeatW = 25.0;
  static constexpr double kMaxCoolingLoss = 0.6;
  static constexpr double kRampS = 1.0;

  // Throws std::invalid_argument on non-physical parameters.
  MotorOverheatInjector(ThermalParams params, double initial_temp_c, FaultWindow window);

  // Advances the winding temperature by dt and returns it in Celsius.
  double Step(double t, double current_a, double dt);
  double temperature_c() const { return temp_c_; }

 private:
  ThermalParams params_;
  FaultWindow window_;
  double temp_c_;
};

// Bursts during which the encoder repeats its last good value.
class EncoderDropoutInjector {
 public:
  static constexpr double kMaxBurstRateHz = 8.0;
  static constexpr double kMinBurstS = 0.006;
  static constexpr double kMaxMeanBurstS = 0.08;

  EncoderDropoutInjector(FaultWindow window, std::uint64_t seed);

  // Returns what the servo and the logger see for a true reading.
  double Apply(double t, double reading, double dt);
  bool in_burst() const { return in_burst_; }

 private:
  double Uniform();

  FaultWindow window_;
  std::mt19937_64 rng_;
  double burst_end_s_ = 0.0;
  double held_ = 0.0;
  bool in_burst_ = false;
};

// Scales the feedback torque and delays it, which eats the loop's phase margin.
class ControllerInstabilityInjector {
 public:
  static constexpr double kMaxExtraGain = 3.0;
  static constexpr int kMaxDelayTicks = 8;

  explicit ControllerInstabilityInjector(FaultWindow window);

  double Apply(double t, double feedback_torque);
  int delay_ticks() const { return delay_ticks_; }

 private:
  FaultWindow window_;
  int delay_ticks_;
  double gain_;
  std::vector<double> history_;
  std::size_t head_ = 0;
};

}  // namespace fleetscope
