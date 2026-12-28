#include <gtest/gtest.h>

#include <algorithm>
#include <cmath>

#include "fleetscope/injectors.h"

namespace fleetscope {
namespace {

TEST(Instability, PassThroughOutsideWindow) {
  ControllerInstabilityInjector c({1.0, 2.0, 1.0});
  EXPECT_DOUBLE_EQ(c.Apply(0.5, 3.0), 3.0);
  EXPECT_DOUBLE_EQ(c.Apply(2.0, -4.0), -4.0);
}

TEST(Instability, AppliesGainAndDelay) {
  ControllerInstabilityInjector c({0.0, 1.0, 1.0});
  ASSERT_EQ(c.delay_ticks(), 8);
  for (int i = 0; i < 40; ++i) {
    const double out = c.Apply(i * 0.002, i + 1.0);
    const double expected = i < 8 ? 0.0 : 4.0 * (i - 8 + 1.0);
    EXPECT_DOUBLE_EQ(out, expected) << "tick " << i;
  }
}

// Closed loop on a unit inertia: the same PD gains must be stable without the
// fault and oscillate with it.
double PeakErrorLate(double severity) {
  constexpr double kDt = 0.002, kW = 25.0;
  ControllerInstabilityInjector c({0.0, 10.0, severity});
  double q = 0.01, qd = 0.0, peak = 0.0;
  for (int i = 0; i < 1500; ++i) {
    const double tau = c.Apply(i * kDt, -kW * kW * q - 2.0 * kW * qd);
    qd += std::clamp(tau, -50.0, 50.0) * kDt;
    q += qd * kDt;
    if (i > 1000) peak = std::max(peak, std::fabs(q));
  }
  return peak;
}

TEST(Instability, DestabilisesAPdLoop) {
  EXPECT_LT(PeakErrorLate(0.0), 1e-6);
  // The torque clamp turns divergence into a limit cycle of roughly 9 mrad.
  EXPECT_GT(PeakErrorLate(1.0), 5e-3);
}

}  // namespace
}  // namespace fleetscope
