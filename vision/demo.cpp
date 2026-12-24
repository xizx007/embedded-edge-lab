#include "pipeline.hpp"
#include <iostream>
#include <thread>

using namespace std::chrono_literals;
using namespace edge;

static void check(bool ok) {
    if (!ok) throw std::runtime_error("pipeline check failed");
}

int main() {
    Feature a{}, b{}, query{};
    a[0] = b[1] = 1;
    const Gallery gallery{{"A", a}, {"B", b}};
    check(identify(a, gallery, 0.0) == "A");
    check(identify(b, gallery, 0.2) == "B");
    check(identify(query, gallery, 0.2) == "unknown");
    check(identify(query, gallery, 1.0) == "A");
    query[0] = std::numeric_limits<float>::quiet_NaN();
    check(identify(query, gallery, 1.0) == "unknown");

    Pipeline<int> stream(2);
    stream.push(101, 101);
    stream.push(102, 102);
    check(stream.push(103, 103) == 101);
    check(!stream.annotate(101, "old"));
    check(stream.annotate(103, identify(b, gallery, 0.2)));
    check(!stream.annotate(103, "duplicate"));
    auto second = stream.take(0ms);
    check(second && second->id == 102 && !second->label);
    check(!stream.annotate(102, "late"));
    auto third = stream.take(0ms);
    check(third && third->id == 103 && third->label == "B");
    std::cout << "101 dropped | 102 unlabelled | 103 B\n";

    // Two bounded queues: one for inference jobs, one for delayed playout.
    Pipeline<int> jobs(4), video(8);
    std::thread capture([&] {
        for (int i = 1; i <= 1000; ++i) {
            video.push(i, i);
            jobs.push(i, i);
        }
        jobs.close();
    });
    std::thread inference([&] {
        while (auto job = jobs.take(0ms))
            video.annotate(job->id, identify(job->frame % 2 ? a : b, gallery, 0.2));
        video.close();
    });
    std::uint64_t last = 0;
    int shown = 0, matched = 0;
    while (auto item = video.take(5ms)) {
        check(item->id > last && item->id == static_cast<std::uint64_t>(item->frame));
        last = item->id;
        ++shown;
        if (item->label) {
            check(*item->label == (item->frame % 2 ? "A" : "B"));
            ++matched;
        }
    }
    capture.join();
    inference.join();
    check(last == 1000);
    std::cout << "Synthetic frames: 1000 | shown: " << shown
              << " | labelled: " << matched << " | wrong labels: 0\n";
}
