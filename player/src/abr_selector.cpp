#include "streamscope/abr_selector.hpp"

const Representation* selectRepresentation(
    const std::vector<Representation>& representations,
    double throughputMbps,
    double bufferSeconds,
    double safetyFactor
)
{
    if (representations.empty())
    {
        return nullptr;
    }

    double bufferFactor = 1.0;

    if (bufferSeconds < 8.0)
    {
        bufferFactor = 0.5;
    }
    else if (bufferSeconds < 20.0)
    {
        bufferFactor = 0.75;
    }

    const double safeThroughputBps =
        throughputMbps * 1'000'000.0 * safetyFactor * bufferFactor;

    const Representation* lowest = &representations.front();
    const Representation* selected = nullptr;

    for (const Representation& representation : representations)
    {
        if (representation.bandwidth < lowest->bandwidth)
        {
            lowest = &representation;
        }

        if (representation.bandwidth <= safeThroughputBps)
        {
            if (
                selected == nullptr ||
                representation.bandwidth > selected->bandwidth
            )
            {
                selected = &representation;
            }
        }
    }

    if (selected != nullptr)
    {
        return selected;
    }

    return lowest;
}

const Representation* AbrStabilityFilter::select(
    const Representation* candidate
)
{
    if (candidate == nullptr)
    {
        current_ = nullptr;
        pendingUpgrade_ = nullptr;
        return nullptr;
    }

    if (current_ == nullptr)
    {
        current_ = candidate;
        return current_;
    }

    if (candidate->bandwidth <= current_->bandwidth)
    {
        pendingUpgrade_ = nullptr;

        if (candidate->bandwidth < current_->bandwidth)
        {
            current_ = candidate;
        }

        return current_;
    }

    if (pendingUpgrade_ == nullptr)
    {
        pendingUpgrade_ = candidate;
        return current_;
    }

    // Both recent measurements support an upgrade. The lower candidate is
    // the highest quality that was safe on both occasions.
    current_ = pendingUpgrade_->bandwidth < candidate->bandwidth
        ? pendingUpgrade_
        : candidate;
    pendingUpgrade_ = nullptr;
    return current_;
}
