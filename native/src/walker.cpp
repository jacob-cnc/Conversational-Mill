// Conversational Mill adaptive core: C++ port of
// convmill/geometry/adaptive/walker.py (the reference engine). MIT licence,
// like the app. Clean-room: written from our own design note
// (docs/adaptive-design.md) and the Python reference only.
//
// Keep this file in step with walker.py: same constants, same rules, same
// order of decisions. tests/test_adaptive_native.py compares the two.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <string>
#include <vector>

namespace py = pybind11;

namespace {

constexpr double PI = 3.14159265358979323846;
constexpr int RIM = 96;
constexpr int FAN = 21;
const double MAX_TURN = 35.0 * PI / 180.0;
const double WIDE_TURN = 75.0 * PI / 180.0;
constexpr double STARVE = 0.12;
constexpr int STARVE_STEPS = 3;
constexpr double OVER_WEIGHT = 0.25;
constexpr double START_MIN = 0.6;
constexpr double SIDE_MIN = 0.5;
constexpr int MAX_SEEDS = 60;
constexpr long MAX_STEPS = 400000;

struct Pt { double x, y; };

struct Pass {
    std::vector<Pt> points;
    std::vector<double> eng;
    bool seed = false;
    double cx = 0, cy = 0, rh = 0;
    std::string link = "lift";
    std::string end;
};

std::vector<double> linspace(double a, double b, int n, bool endpoint = true) {
    std::vector<double> v(n);
    double d = endpoint ? (n > 1 ? (b - a) / (n - 1) : 0.0) : (b - a) / n;
    for (int i = 0; i < n; ++i) v[i] = a + d * i;
    return v;
}

class Walker {
  public:
    Walker(uint8_t *mat, const uint8_t *ok, int nx, int ny, double x0, double y0, double h,
           double radius, double target, double limit, double step, double helix_radius,
           int side, bool keep_side = false)
        : mat_(mat), ok_(ok), nx_(nx), ny_(ny), x0_(x0), y0_(y0), h_(h), R_(radius),
          target_(target), limit_(limit), step_(step), hr_(helix_radius), side_(side),
          keep_side_(keep_side) {
        for (int i = 0; i < RIM; ++i) {
            double a = 2 * PI * i / RIM;
            ca_[i] = std::cos(a);
            sa_[i] = std::sin(a);
        }
        rim_r_ = std::max(R_ - 0.6 * h_, 0.5 * R_);
    }

    std::vector<Pass> passes;
    long steps = 0;
    std::vector<std::string> notes;

    long left_cells() const {
        long n = 0;
        for (long i = 0, e = long(nx_) * ny_; i < e; ++i) n += mat_[i] != 0;
        return n;
    }

    // starts: centres already clear of material (walker.py run()); when
    // given, no first helix seed: passes start from them
    void run(double x, double y, const std::vector<Pt> &starts) {
        bool have = !starts.empty();
        Pt here{x, y};
        if (have) visited_.insert(visited_.end(), starts.begin(), starts.end());
        for (int s = 0; s < MAX_SEEDS; ++s) {
            if (!have) {
                passes.push_back(seed(x, y));
                here = passes.back().points.back();
            }
            have = false;
            while (steps < MAX_STEPS) {
                size_t k;
                double sx, sy, heading;
                if (!next_start(here, k, sx, sy, heading)) break;
                std::string link = clear_line(here, {sx, sy}) ? "down" : "lift";
                Pass ps = walk(sx, sy, heading);
                ps.link = link;
                double emax = 0;
                for (double e : ps.eng) emax = std::max(emax, e);
                if (ps.points.size() < 2 || emax < STARVE * target_) {
                    visited_.erase(visited_.begin() + k);
                } else {
                    visited_.insert(visited_.end(), ps.points.begin() + 1, ps.points.end());
                }
                if (ps.points.size() < 2) continue;
                here = ps.points.back();
                passes.push_back(std::move(ps));
            }
            if (steps >= MAX_STEPS) {
                notes.push_back("adaptive: step budget reached, material may be left");
                break;
            }
            Pt nxt;
            if (!reseed(nxt)) break;
            x = nxt.x;
            y = nxt.y;
        }
    }

  private:
    uint8_t *mat_;
    const uint8_t *ok_;
    int nx_, ny_;
    double x0_, y0_, h_, R_, target_, limit_, step_, hr_;
    int side_;
    bool keep_side_;
    double ca_[RIM], sa_[RIM];
    double rim_r_;
    std::vector<Pt> visited_;

    inline bool cell(const uint8_t *m, double x, double y) const {
        double fc = std::floor((x - x0_) / h_), fr = std::floor((y - y0_) / h_);
        if (fc < 0 || fr < 0 || fc >= nx_ || fr >= ny_) return false;
        return m[long(fr) * nx_ + long(fc)] != 0;
    }
    inline bool allowed(double x, double y) const { return cell(ok_, x, y); }

    double engagement(double x, double y) const {
        int hit = 0;
        for (int i = 0; i < RIM; ++i) hit += cell(mat_, x + rim_r_ * ca_[i], y + rim_r_ * sa_[i]);
        return hit * (2 * PI / RIM);
    }

    // material on the rim lies on the other side of heading th from the cut
    // side (walker.py wrong_side)
    bool wrong_side(double x, double y, double th) const {
        double mx = 0, my = 0;
        for (int i = 0; i < RIM; ++i)
            if (cell(mat_, x + rim_r_ * ca_[i], y + rim_r_ * sa_[i])) {
                mx += ca_[i];
                my += sa_[i];
            }
        return (std::cos(th) * my - std::sin(th) * mx) * side_ > 0;
    }

    void stamp_disc(double x, double y, double radius) {
        // a cell is cleared when its centre lies within radius: per row, the
        // cleared columns form one span, so clear it with fill
        int r0 = std::max(int(std::floor((y - radius - y0_) / h_)), 0);
        int r1 = std::min(int(std::ceil((y + radius - y0_) / h_)), ny_ - 1);
        double r2 = radius * radius;
        for (int r = r0; r <= r1; ++r) {
            double dy = y0_ + (r + 0.5) * h_ - y;
            double w2 = r2 - dy * dy;
            if (w2 < 0) continue;
            double w = std::sqrt(w2);
            // centres x0 + (c + 0.5) h within [x - w, x + w]
            int c0 = std::max(int(std::ceil((x - w - x0_) / h_ - 0.5)), 0);
            int c1 = std::min(int(std::floor((x + w - x0_) / h_ - 0.5)), nx_ - 1);
            if (c1 >= c0) std::fill(mat_ + long(r) * nx_ + c0, mat_ + long(r) * nx_ + c1 + 1, 0);
        }
    }

  public:
    bool clear_line(Pt a, Pt b) const {
        double d = std::hypot(b.x - a.x, b.y - a.y);
        int n = std::max(2, int(d / h_) + 1);
        for (int i = 0; i < n; ++i) {
            double t = double(i) / (n - 1);
            if (!allowed(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)) return false;
        }
        for (double f : {0.3, 0.65, 1.0}) {
            double r = f * rim_r_;
            for (int i = 0; i < n; ++i) {
                double t = double(i) / (n - 1);
                double xs = a.x + (b.x - a.x) * t, ys = a.y + (b.y - a.y) * t;
                for (int j = 0; j < RIM; j += 2)
                    if (cell(mat_, xs + r * ca_[j], ys + r * sa_[j])) return false;
            }
        }
        return true;
    }

  private:
    Pass seed(double x, double y) {
        double rh = hr_;
        bool fits = false;
        while (rh > 0.02 * R_) {
            bool all = true;
            for (int i = 0; i < 48 && all; ++i) {
                double a = 2 * PI * i / 48;
                all = allowed(x + rh * std::cos(a), y + rh * std::sin(a));
            }
            if (all) { fits = true; break; }
            rh *= 0.7;
        }
        if (!fits) rh = 0.0;
        stamp_disc(x, y, R_ + rh);
        if (rh > 0) {
            for (int i = 0; i < 48; ++i) {
                double a = 2 * PI * i / 48;
                visited_.push_back({x + rh * std::cos(a), y + rh * std::sin(a)});
            }
        } else {
            visited_.push_back({x, y});
        }
        visited_.push_back({x, y});
        Pass p;
        p.points.push_back({x + rh, y});
        p.seed = true;
        p.cx = x; p.cy = y; p.rh = rh;
        return p;
    }

    bool next_start(Pt here, size_t &k, double &sx, double &sy, double &heading) {
        double far = R_ + 1.5 * step_;
        std::vector<Pt> live;
        std::vector<double> mxs, mys;
        live.reserve(visited_.size());
        for (const Pt &v : visited_) {
            int hit = 0;
            double mx = 0, my = 0;
            for (int i = 0; i < RIM; ++i) {
                if (cell(mat_, v.x + far * ca_[i], v.y + far * sa_[i])) {
                    ++hit;
                    mx += ca_[i];
                    my += sa_[i];
                }
            }
            if (hit * (2 * PI / RIM) >= START_MIN * target_) {
                live.push_back(v);
                mxs.push_back(mx);
                mys.push_back(my);
            }
        }
        visited_.swap(live);
        if (visited_.empty()) return false;
        double best = std::numeric_limits<double>::infinity();
        for (size_t i = 0; i < visited_.size(); ++i) {
            double d = std::hypot(visited_[i].x - here.x, visited_[i].y - here.y);
            if (d < best) { best = d; k = i; }
        }
        double mx = mxs[k], my = mys[k];
        if (std::fabs(mx) + std::fabs(my) < 1e-9) {
            for (int i = 0; i < RIM; ++i)
                if (cell(mat_, visited_[k].x + far * ca_[i], visited_[k].y + far * sa_[i])) {
                    mx = ca_[i]; my = sa_[i]; break;
                }
        }
        heading = std::atan2(my, mx) + side_ * PI / 2;
        sx = visited_[k].x;
        sy = visited_[k].y;
        return true;
    }

    Pass walk(double x, double y, double heading) {
        Pass out;
        out.points.push_back({x, y});
        static const std::vector<double> fan = linspace(-MAX_TURN, MAX_TURN, FAN);
        static const std::vector<double> wide = linspace(-WIDE_TURN, WIDE_TURN, 2 * FAN - 1);
        static const std::vector<double> around = linspace(-PI, PI, 4 * FAN, false);
        struct Try { const std::vector<double> *d; double s; };
        const Try tries[4] = {{&fan, step_}, {&fan, 0.5 * step_}, {&wide, step_}, {&wide, 0.5 * step_}};
        const Try first[2] = {{&around, step_}, {&around, 0.5 * step_}};
        struct Pending { double x, y, e; };
        std::vector<Pending> pending;
        double prev_d = 0.0;
        std::string why = "budget";
        while (steps < MAX_STEPS) {
            bool found = false;
            double bx = 0, by = 0, bth = 0, be = 0, bd = 0;
            bool is_first = out.points.size() == 1 && pending.empty();
            const Try *list = is_first ? first : tries;
            int nt = is_first ? 2 : 4;
            for (int t = 0; t < nt && !found; ++t) {
                const std::vector<double> &deltas = *list[t].d;
                double s = list[t].s;
                double best = std::numeric_limits<double>::infinity();
                for (double d : deltas) {
                    double th = heading - side_ * d;
                    double c = std::cos(th), sn = std::sin(th);
                    double qx = x + s * c, qy = y + s * sn;
                    if (!allowed(qx, qy) || !allowed(x + 0.5 * s * c, y + 0.5 * s * sn)) continue;
                    // the worse of the step's middle and end (see walker.py)
                    double e = std::max(engagement(x + 0.5 * s * c, y + 0.5 * s * sn),
                                        engagement(qx, qy));
                    if (e > limit_) continue;
                    if (keep_side_ && e >= SIDE_MIN * target_ && wrong_side(qx, qy, th)) continue;
                    double cost = (e > target_ ? OVER_WEIGHT * (e - target_) : target_ - e) +
                                  0.05 * target_ * std::fabs(d - prev_d) / MAX_TURN;
                    if (cost < best) {
                        best = cost;
                        bx = qx; by = qy; bth = th; be = e; bd = d;
                        found = true;
                    }
                }
            }
            if (!found) { why = "blocked"; break; }
            x = bx; y = by; heading = bth; prev_d = bd;
            ++steps;
            if (be < STARVE * target_) {
                pending.push_back({x, y, be});
                if (int(pending.size()) >= STARVE_STEPS) { why = "starved"; break; }
                continue;
            }
            pending.push_back({x, y, be});
            for (const Pending &q : pending) {
                const Pt &pv = out.points.back();
                stamp_disc(0.5 * (pv.x + q.x), 0.5 * (pv.y + q.y), R_);
                stamp_disc(q.x, q.y, R_);
                out.points.push_back({q.x, q.y});
                out.eng.push_back(q.e);
            }
            pending.clear();
        }
        out.end = why;
        return out;
    }

    bool reseed(Pt &out) {
        double total = 0;
        for (long i = 0, e = long(nx_) * ny_; i < e; ++i) total += mat_[i] != 0;
        if (total * h_ * h_ < (0.25 * R_) * (0.25 * R_)) return false;
        int stride = std::max(1, int(step_ / h_));
        double best = -1;
        for (int r = 0; r < ny_; r += stride) {
            for (int c = 0; c < nx_; c += stride) {
                if (!ok_[long(r) * nx_ + c]) continue;
                double xs = x0_ + (c + 0.5) * h_, ys = y0_ + (r + 0.5) * h_;
                int score = 0;
                for (double f : {0.35, 0.7, 0.95})
                    for (int j = 0; j < RIM; j += 2)
                        score += cell(mat_, xs + f * R_ * ca_[j], ys + f * R_ * sa_[j]);
                if (score > best) { best = score; out = {xs, ys}; }
            }
        }
        return best >= 0.5 * (RIM / 2);
    }
};

using U8 = py::array_t<uint8_t, py::array::c_style>;

py::dict walk(U8 material, U8 allowed, double x0, double y0, double h, double radius,
              double target, double limit, double step, double helix_radius, int side,
              double seed_x, double seed_y,
              py::array_t<double, py::array::c_style | py::array::forcecast> starts,
              bool keep_side) {
    std::vector<Pt> st;
    if (starts.size()) {
        if (starts.ndim() != 2 || starts.shape(1) != 2)
            throw std::invalid_argument("starts must be an (n, 2) array");
        auto s = starts.unchecked<2>();
        for (py::ssize_t i = 0; i < s.shape(0); ++i) st.push_back({s(i, 0), s(i, 1)});
    }
    if (material.ndim() != 2 || allowed.ndim() != 2 || material.shape(0) != allowed.shape(0) ||
        material.shape(1) != allowed.shape(1))
        throw std::invalid_argument("material and allowed must be 2D arrays of the same shape");
    int ny = int(material.shape(0)), nx = int(material.shape(1));
    Walker w(material.mutable_data(), allowed.data(), nx, ny, x0, y0, h, radius, target, limit,
             step, helix_radius, side, keep_side);
    {
        py::gil_scoped_release nogil;
        w.run(seed_x, seed_y, st);
    }
    py::list passes;
    for (const Pass &p : w.passes) {
        py::dict d;
        py::array_t<double> pts({py::ssize_t(p.points.size()), py::ssize_t(2)});
        auto a = pts.mutable_unchecked<2>();
        for (size_t i = 0; i < p.points.size(); ++i) {
            a(i, 0) = p.points[i].x;
            a(i, 1) = p.points[i].y;
        }
        d["points"] = pts;
        d["eng"] = p.eng;
        d["seed"] = p.seed ? py::object(py::make_tuple(p.cx, p.cy, p.rh)) : py::object(py::none());
        d["link"] = p.link;
        d["end"] = p.end;
        passes.append(d);
    }
    py::dict res;
    res["passes"] = passes;
    res["left_cells"] = w.left_cells();
    res["steps"] = w.steps;
    res["notes"] = w.notes;
    return res;
}

py::list clear_lines(U8 material, U8 allowed, double x0, double y0, double h, double radius,
                     py::list segments) {
    int ny = int(material.shape(0)), nx = int(material.shape(1));
    Walker w(material.mutable_data(), allowed.data(), nx, ny, x0, y0, h, radius, 1, 1, 1, 0, 1);
    py::list out;
    for (auto item : segments) {
        auto t = item.cast<std::tuple<double, double, double, double>>();
        out.append(w.clear_line({std::get<0>(t), std::get<1>(t)}, {std::get<2>(t), std::get<3>(t)}));
    }
    return out;
}

}  // namespace

py::dict check_samples(py::array_t<uint8_t, py::array::c_style> walk,
                       py::array_t<uint8_t, py::array::c_style> full, double x0, double y0,
                       double h, double radius, double rim, py::list kinds, py::list data);

py::list fit_polyline(py::array_t<double, py::array::c_style | py::array::forcecast> pts,
                      double tol);

PYBIND11_MODULE(convmill_adaptive_core, m) {
    m.doc() = "Conversational Mill adaptive clearing core (C++ port of walker.py)";
    m.attr("VERSION") = "0.3.0";   // 0.2: walk() takes starts, keep_side; 0.3: check links
    m.def("walk", &walk, "Run the adaptive walker on a material bitmap (modified in place)",
          py::arg("material"), py::arg("allowed"), py::arg("x0"), py::arg("y0"), py::arg("h"),
          py::arg("radius"), py::arg("target"), py::arg("limit"), py::arg("step"),
          py::arg("helix_radius"), py::arg("side"), py::arg("seed_x"), py::arg("seed_y"),
          py::arg("starts"), py::arg("keep_side"));
    m.def("clear_lines", &clear_lines, "Stay-down test for straight links on the current bitmap",
          py::arg("material"), py::arg("allowed"), py::arg("x0"), py::arg("y0"), py::arg("h"),
          py::arg("radius"), py::arg("segments"));
    m.def("fit_polyline", &fit_polyline, "Lines and arcs through a polyline (port of fit.py)",
          py::arg("points"), py::arg("tol"));
    m.def("check_samples", &check_samples,
          "Independent engagement check (port of check.py), bitmaps modified in place",
          py::arg("walk"), py::arg("full"), py::arg("x0"), py::arg("y0"), py::arg("h"),
          py::arg("radius"), py::arg("rim"), py::arg("kinds"), py::arg("data"));
}
