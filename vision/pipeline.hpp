#pragma once

#include <array>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <limits>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace edge {

using Feature = std::array<float, 128>;
using Gallery = std::vector<std::pair<std::string, Feature>>;

inline std::string identify(const Feature& query, const Gallery& gallery, double threshold) {
    if (!std::isfinite(threshold) || threshold < 0)
        throw std::invalid_argument("invalid distance threshold");
    double best = std::numeric_limits<double>::infinity();
    std::string label = "unknown";
    for (const auto& [name, reference] : gallery) {
        double sum = 0;
        for (std::size_t i = 0; i < query.size(); ++i) {
            const double delta = double(query[i]) - reference[i];
            sum += delta * delta;
        }
        if (sum < best) {
            best = sum;
            label = name;
        }
    }
    return std::sqrt(best) <= threshold ? label : "unknown";
}

// Frame owns the image handle in a board integration. Never retain an MMAP
// pointer after handing that buffer back to the camera.
template<class Frame>
class Pipeline {
public:
    using Id = std::uint64_t;
    struct Output {
        Id id;
        Frame frame;
        std::optional<std::string> label;
    };

    explicit Pipeline(std::size_t capacity) : capacity_(capacity) {
        if (!capacity) throw std::invalid_argument("empty queue");
    }

    std::optional<Id> push(Id id, Frame frame) {
        std::lock_guard<std::mutex> guard(lock_);
        if (closed_ || (last_ && id <= *last_))
            throw std::logic_error("closed or out of order");
        std::optional<Id> dropped;
        if (frames_.size() == capacity_) {
            dropped = frames_.front().id;
            frames_.pop_front();
        }
        frames_.push_back({id, std::move(frame), std::nullopt});
        last_ = id;
        ready_.notify_one();
        return dropped;
    }

    // Results for already dropped or streamed frames cannot affect later frames.
    bool annotate(Id id, std::string label) {
        std::lock_guard<std::mutex> guard(lock_);
        for (auto& slot : frames_) {
            if (slot.id == id && !slot.label) {
                slot.label = std::move(label);
                ready_.notify_one();
                return true;
            }
        }
        return false;
    }

    template<class Rep, class Period>
    std::optional<Output> take(std::chrono::duration<Rep, Period> budget) {
        std::unique_lock<std::mutex> guard(lock_);
        ready_.wait(guard, [&] { return closed_ || !frames_.empty(); });
        if (frames_.empty()) return std::nullopt;
        // One streaming consumer. A flood of newer frames cannot restart the timer.
        ready_.wait_for(guard, budget, [&] { return closed_ || frames_.front().label.has_value(); });
        Output result = std::move(frames_.front());
        frames_.pop_front();
        return result;
    }

    void close() {
        std::lock_guard<std::mutex> guard(lock_);
        closed_ = true;
        ready_.notify_all();
    }

private:
    const std::size_t capacity_;
    std::deque<Output> frames_;
    std::optional<Id> last_;
    std::mutex lock_;
    std::condition_variable ready_;
    bool closed_ = false;
};

} // namespace edge
