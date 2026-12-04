#pragma once

#include "streamscope/hls_manifest.hpp"

#include <vector>

const Representation* selectRepresentation(
    const std::vector<Representation>& representations,
    double throughputMbps,
    double bufferSeconds,
    double safetyFactor = 0.80
);

class AbrStabilityFilter
{
public:
    const Representation* select(const Representation* candidate);

private:
    const Representation* current_ = nullptr;
    const Representation* pendingUpgrade_ = nullptr;
};
