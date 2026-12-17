// C++ port of convmill/geometry/adaptive/fit.py (lines and arcs through a
// dense polyline within a tolerance). Keep it in step with fit.py.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <cmath>
#include <optional>
#include <vector>

namespace py = pybind11;

namespace {

constexpr double FPI = 3.14159265358979323846;
constexpr double MAX_R = 1000.0;

struct P2 { double x, y; };
struct Seg { bool arc; double a, b, c, d, e; };   // line x0 y0 x1 y1 | arc cx cy r a0 sweep

bool line_ok(const std::vector<P2> &p, long i, long j, double tol) {
    P2 a = p[i], b = p[j];
    double dx = b.x - a.x, dy = b.y - a.y, L2 = dx * dx + dy * dy;
    for (long k = i; k <= j; ++k) {
        double t = 0;
        if (L2 >= 1e-24) t = std::min(1.0, std::max(0.0, ((p[k].x - a.x) * dx + (p[k].y - a.y) * dy) / L2));
        if (std::hypot(p[k].x - a.x - t * dx, p[k].y - a.y - t * dy) > tol) return false;
    }
    return true;
}

std::optional<Seg> arc_of(const std::vector<P2> &p, long i, long j, double tol) {
    long n = j - i + 1;
    if (n < 3) return std::nullopt;
    P2 A = p[i], M = p[i + n / 2], B = p[j];
    double d = 2 * (A.x * (M.y - B.y) + M.x * (B.y - A.y) + B.x * (A.y - M.y));
    if (std::fabs(d) < 1e-14) return std::nullopt;
    double sa = A.x * A.x + A.y * A.y, sb = M.x * M.x + M.y * M.y, sc = B.x * B.x + B.y * B.y;
    double ux = (sa * (M.y - B.y) + sb * (B.y - A.y) + sc * (A.y - M.y)) / d;
    double uy = (sa * (B.x - M.x) + sb * (A.x - B.x) + sc * (M.x - A.x)) / d;
    double r = std::hypot(A.x - ux, A.y - uy);
    if (r > MAX_R) return std::nullopt;
    for (long k = i; k <= j; ++k)
        if (std::fabs(std::hypot(p[k].x - ux, p[k].y - uy) - r) > tol) return std::nullopt;
    double a0 = std::atan2(A.y - uy, A.x - ux), prev = a0, ang = a0;
    bool up = true, down = true;
    for (long k = i + 1; k <= j; ++k) {
        double raw = std::atan2(p[k].y - uy, p[k].x - ux);
        double dd = raw - prev;
        dd -= 2 * FPI * std::floor((dd + FPI) / (2 * FPI));   // into [-pi, pi)
        prev = raw;
        ang += dd;
        if (!(dd > -1e-12)) up = false;
        if (!(dd < 1e-12)) down = false;
    }
    if (!(up || down)) return std::nullopt;
    double sweep = ang - a0;
    if (std::fabs(sweep) >= 2 * FPI - 1e-6 || std::fabs(sweep) < 1e-9) return std::nullopt;
    return Seg{true, ux, uy, r, a0, sweep};
}

std::optional<Seg> piece(const std::vector<P2> &p, long i, long j, double tol) {
    if (line_ok(p, i, j, tol)) return Seg{false, p[i].x, p[i].y, p[j].x, p[j].y};
    return arc_of(p, i, j, tol);
}

}  // namespace

py::list fit_polyline(py::array_t<double, py::array::c_style | py::array::forcecast> pts,
                      double tol) {
    auto a = pts.unchecked<2>();
    double ds = std::max(20 * tol, 0.005);
    std::vector<P2> p;
    if (a.shape(0) > 0) p.push_back({a(0, 0), a(0, 1)});
    for (py::ssize_t k = 1; k < a.shape(0); ++k) {
        P2 s{a(k - 1, 0), a(k - 1, 1)}, e{a(k, 0), a(k, 1)};
        int n = int(std::ceil(std::hypot(e.x - s.x, e.y - s.y) / ds));
        if (n > 1) {
            for (int m = 1; m <= n; ++m) {
                double t = double(m) / n;
                p.push_back({s.x + (e.x - s.x) * t, s.y + (e.y - s.y) * t});
            }
        } else {
            p.push_back(e);
        }
    }
    std::vector<P2> q;
    for (size_t k = 0; k < p.size(); ++k)
        if (k == 0 || std::hypot(p[k].x - p[k - 1].x, p[k].y - p[k - 1].y) > 1e-9) q.push_back(p[k]);
    py::list out;
    long i = 0, n = long(q.size());
    while (i < n - 1) {
        long best_j = i + 1, j = i + 2, step = 1, lo_fail = -1;
        std::optional<Seg> best;
        while (j < n) {
            auto pc = piece(q, i, j, tol);
            if (!pc) { lo_fail = j; break; }
            best_j = j; best = pc;
            step *= 2;
            j = i + 1 + step;
        }
        if (lo_fail < 0 && j >= n && best_j < n - 1) {
            auto pc = piece(q, i, n - 1, tol);
            if (pc) { best_j = n - 1; best = pc; }
            else lo_fail = n - 1;
        }
        if (lo_fail >= 0) {
            long lo = best_j, hi = lo_fail;
            while (hi - lo > 1) {
                long mid = (lo + hi) / 2;
                auto pc = piece(q, i, mid, tol);
                if (!pc) hi = mid;
                else { lo = mid; best = pc; }
            }
            best_j = lo;
        }
        if (!best || !best->arc) {
            out.append(py::make_tuple("L", q[i].x, q[i].y, q[best_j].x, q[best_j].y));
        } else {
            out.append(py::make_tuple("A", best->a, best->b, best->c, best->d, best->e));
        }
        i = best_j;
    }
    return out;
}
