// C++ port of the independent engagement check
// (convmill/geometry/adaptive/check.py). Deliberately shares no code with
// walker.cpp: its own bitmap helpers, its own rim. Keep it in step with
// check.py.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace py = pybind11;

namespace {

constexpr double CPI = 3.14159265358979323846;
constexpr int CRIM = 120;

struct Bitmap {
    uint8_t *m;
    int nx, ny;
    double x0, y0, h;
    bool at(double x, double y) const {
        double c = std::floor((x - x0) / h), r = std::floor((y - y0) / h);
        if (c < 0 || r < 0 || c >= nx || r >= ny) return false;
        return m[long(r) * nx + long(c)] != 0;
    }
    void clear_disc(double x, double y, double radius) {
        int r0 = std::max(int(std::floor((y - radius - y0) / h)), 0);
        int r1 = std::min(int(std::ceil((y + radius - y0) / h)), ny - 1);
        for (int r = r0; r <= r1; ++r) {
            double dy = y0 + (r + 0.5) * h - y;
            double w2 = radius * radius - dy * dy;
            if (w2 < 0) continue;
            double w = std::sqrt(w2);
            int c0 = std::max(int(std::ceil((x - w - x0) / h - 0.5)), 0);
            int c1 = std::min(int(std::floor((x + w - x0) / h - 0.5)), nx - 1);
            for (int c = c0; c <= c1; ++c) m[long(r) * nx + c] = 0;
        }
    }
};

using U8 = py::array_t<uint8_t, py::array::c_style>;
using F64 = py::array_t<double, py::array::c_style | py::array::forcecast>;

}  // namespace

py::dict check_samples(U8 walk, U8 full, double x0, double y0, double h, double radius,
                       double rim, py::list kinds, py::list data) {
    int ny = int(walk.shape(0)), nx = int(walk.shape(1));
    Bitmap a{walk.mutable_data(), nx, ny, x0, y0, h};
    Bitmap b{full.mutable_data(), nx, ny, x0, y0, h};
    double ca[CRIM], sa[CRIM];
    for (int i = 0; i < CRIM; ++i) {
        ca[i] = std::cos(2 * CPI * i / CRIM);
        sa[i] = std::sin(2 * CPI * i / CRIM);
    }
    auto measure = [&](double x, double y) {
        int hit = 0;
        for (int i = 0; i < CRIM; ++i) hit += a.at(x + rim * ca[i], y + rim * sa[i]);
        return hit * (360.0 / CRIM);
    };
    std::vector<double> eng;
    double worst = -1, wx = 0, wy = 0, link = 0, lap = 0;
    std::vector<double> links;                          // worst per link, in order
    for (size_t n = 0; n < kinds.size(); ++n) {
        int kind = kinds[n].cast<int>();
        F64 arr = data[n].cast<F64>();
        const double *p = arr.data();
        if (kind == 0) {                                 // seed: cx, cy, rh
            a.clear_disc(p[0], p[1], radius + p[2]);
            b.clear_disc(p[0], p[1], radius + p[2]);
            continue;
        }
        long count = long(arr.shape(0));
        if (kind == 1) {                                 // stay-down link samples
            double one = 0;
            for (long k = 0; k < count; ++k) one = std::max(one, measure(p[2 * k], p[2 * k + 1]));
            link = std::max(link, one);
            links.push_back(one);
            continue;
        }
        for (long k = 0; k < count; ++k) {
            double x = p[2 * k], y = p[2 * k + 1];
            if (kind == 3) {                             // lap: radial depth on the full material
                for (double r = rim; r > 0.5 * radius; r -= 0.5 * h) {
                    bool any = false;
                    for (int i = 0; i < CRIM && !any; ++i) any = b.at(x + r * ca[i], y + r * sa[i]);
                    if (!any) break;
                    lap = std::max(lap, radius - r + 0.5 * h);
                }
            } else {                                     // cut: engagement angle
                double e = measure(x, y);
                if (e > worst) { worst = e; wx = x; wy = y; }
                eng.push_back(e);
            }
            a.clear_disc(x, y, radius);
            b.clear_disc(x, y, radius);
        }
    }
    py::dict out;
    out["eng"] = py::array_t<double>(py::ssize_t(eng.size()), eng.data());
    out["max_at"] = worst >= 0 ? py::object(py::make_tuple(wx, wy)) : py::object(py::none());
    out["link_deg"] = link;
    py::list link_list;
    for (double v : links) link_list.append(v);
    out["links"] = link_list;
    out["lap_depth"] = lap;
    return out;
}
