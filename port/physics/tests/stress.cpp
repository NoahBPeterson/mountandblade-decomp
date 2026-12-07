// physics_stress: stress and correctness test of the Newton 1.x -> Jolt adapter (newton_jolt.cpp) through the Newton
// calls src/ makes, stepped the way PhysSet::update (src/game/terrain/poly_mesh.cpp) steps a world: the frame's dt cut
// into substeps of 0.018 s (x1.5 when dt > 0.075), each one NewtonUpdate. The adapter clamps every update to
// [1 ms, 1/60 s] as Newton 1.53 did, so a slow frame rate runs more updates per frame, not longer ones.
//
// Checks, each at 100, 10 and 1 frames per second:
//   freefall   one capsule falling 1 s: height against the integrator's own recurrence (gravity, Newton's per-update
//              damping), so the stepping and the dt clamp are exact
//   collide    two capsules meeting head-on at 30 m/s each (the game's velocity clamp): no tunnelling, momentum kept,
//              they separate (restitution 0.5, the game's default material)
//   floor      a capsule driven into the tree-collision ground at 30 m/s: it stays above the ground
//   pile N     N capsules dropped in 4 staggered layers onto the ground, simulated 4 s: none below the ground, none
//              through it, no overlap past 4 cm (Jolt's 2 cm slop plus the 1-position-iteration solver), none faster than 1.5 m/s, the pile's mean height, Jolt
//              cache overflows, and the update cost (ms per NewtonUpdate, simulated seconds per wall second)
//
// usage: physics_stress [--pile N ...] [--fps F ...] [--seconds S] [--quick]
//   default: piles of 100, 1000, 10000 and 100000 capsules; --pile 1000000 for the million (needs ~4 GB and minutes)
// Exit status 0 when every check passes.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstdarg>
#include <cstring>
#include <string>
#include <unordered_map>
#include <vector>

struct NewtonWorld; struct NewtonBody; struct NewtonCollision;
extern "C" {
NewtonWorld* NewtonCreate(void*, void*);
void NewtonDestroy(const NewtonWorld*);
void NewtonUpdate(const NewtonWorld*, float);
void NewtonSetSolverModel(const NewtonWorld*, int);
void NewtonSetWorldSize(const NewtonWorld*, const float*, const float*);
int NewtonMaterialGetDefaultGroupID(const NewtonWorld*);
void NewtonMaterialSetDefaultSoftness(const NewtonWorld*, int, int, float);
void NewtonMaterialSetDefaultElasticity(const NewtonWorld*, int, int, float);
void NewtonMaterialSetDefaultFriction(const NewtonWorld*, int, int, float, float);
NewtonCollision* NewtonCreateCapsule(const NewtonWorld*, float, float, const float*);
NewtonCollision* NewtonCreateTreeCollision(const NewtonWorld*, int);
void NewtonTreeCollisionBeginBuild(const NewtonCollision*);
void NewtonTreeCollisionAddFace(const NewtonCollision*, int, const float*, int, int);
void NewtonTreeCollisionEndBuild(const NewtonCollision*, int);
void NewtonReleaseCollision(const NewtonWorld*, const NewtonCollision*);
void NewtonConvexCollisionCalculateInertialMatrix(const NewtonCollision*, float*, float*);
NewtonBody* NewtonCreateBody(const NewtonWorld*, const NewtonCollision*);
void NewtonBodySetMatrix(const NewtonBody*, const float*);
void NewtonBodyGetMatrix(const NewtonBody*, float*);
void NewtonBodySetVelocity(const NewtonBody*, const float*);
void NewtonBodyGetVelocity(const NewtonBody*, float*);
void NewtonBodyAddForce(const NewtonBody*, const float*);
void NewtonBodySetMassMatrix(const NewtonBody*, float, float, float, float);
int NewtonBodyGetSleepingState(const NewtonBody*);
// port extensions (newton_jolt.cpp)
void mbp_newton_set_capacity(unsigned, unsigned, unsigned);
unsigned mbp_newton_update_errors(const NewtonWorld*);
}

namespace {

const float kG = 9.8f;
const float kR = 0.1f, kH = 0.5f;                       // capsule radius, total length (cap to cap) along its local X
const float kHalfCyl = std::max(kH * 0.5f - kR, 0.05f);  // 1.53's rule (NEWTON_USAGE.md)
const float kLinDamp = 0.1045f;                          // Newton 1.53's default linear damping, per update

struct Sim {
    NewtonWorld* w = nullptr;
    NewtonCollision* cap = nullptr;
    std::vector<NewtonBody*> bodies;
    bool gravity = true;
    double simTime = 0, wall = 0, worstUpdate = 0;
    long updates = 0;
};

void make_world(Sim& s, unsigned capacity)
{
    unsigned n = std::max(capacity, 512u);
    mbp_newton_set_capacity(n, std::max(1024u, n * 4), std::max(2048u, n * 8));
    s.w = NewtonCreate(nullptr, nullptr);
    NewtonSetSolverModel(s.w, 6);                         // PhysSet::create_world's settings
    float mn[3] = {-1000, -1000, -100}, mx[3] = {1000, 1000, 1000};
    NewtonSetWorldSize(s.w, mn, mx);
    int m = NewtonMaterialGetDefaultGroupID(s.w);
    NewtonMaterialSetDefaultSoftness(s.w, m, m, 0.1f);
    NewtonMaterialSetDefaultElasticity(s.w, m, m, 0.5f);
    NewtonMaterialSetDefaultFriction(s.w, m, m, 1.1f, 0.9f);
    float id[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
    s.cap = NewtonCreateCapsule(s.w, kR, kH, id);
}

void add_ground(Sim& s, float half)
{
    NewtonCollision* t = NewtonCreateTreeCollision(s.w, 0);
    NewtonTreeCollisionBeginBuild(t);
    float q[12] = {-half, -half, 0, half, -half, 0, half, half, 0, -half, half, 0};
    NewtonTreeCollisionAddFace(t, 4, q, 12, 0);
    NewtonTreeCollisionEndBuild(t, 0);
    NewtonCreateBody(s.w, t);
    NewtonReleaseCollision(s.w, t);
}

NewtonBody* add_capsule(Sim& s, float x, float y, float z, bool alongY)
{
    NewtonBody* b = NewtonCreateBody(s.w, s.cap);
    float in[3], org[3];
    NewtonConvexCollisionCalculateInertialMatrix(s.cap, in, org);
    NewtonBodySetMassMatrix(b, 1.0f, in[0], in[1], in[2]);
    float m[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1};
    if (alongY) { m[0] = 0; m[1] = 1; m[4] = -1; m[5] = 0; }
    NewtonBodySetMatrix(b, m);
    s.bodies.push_back(b);
    return b;
}

// one rendered frame of length dt, as PhysSet::update cuts it (one world: step 0.018)
void frame(Sim& s, float dt)
{
    float step = 0.018f * (dt > 0.075f ? 1.5f : 1.0f);
    while (dt > 1e-4f) {
        float sub = std::min(dt, step);
        dt -= sub;
        if (s.gravity)
            for (NewtonBody* b : s.bodies)                // apply_force_and_torque: gravity on awake bodies only
                if (NewtonBodyGetSleepingState(b)) {
                    float f[3] = {0, 0, -kG};
                    NewtonBodyAddForce(b, f);
                }
        auto t0 = std::chrono::steady_clock::now();
        NewtonUpdate(s.w, sub);
        double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        s.wall += ms / 1000.0;
        s.worstUpdate = std::max(s.worstUpdate, ms);
        s.updates++;
        s.simTime += std::min(std::max(sub, 0.001f), 1.0f / 60.0f);
    }
}

void run_for(Sim& s, float fps, double seconds)
{
    while (s.simTime < seconds - 1e-6)
        frame(s, 1.0f / fps);
}

void pos(NewtonBody* b, float* p, float* axis)
{
    float m[16];
    NewtonBodyGetMatrix(b, m);
    p[0] = m[12]; p[1] = m[13]; p[2] = m[14];
    if (axis) { axis[0] = m[0]; axis[1] = m[1]; axis[2] = m[2]; }
}

int g_fail = 0;
void verdict(bool ok, const char* what, const std::string& detail)
{
    printf("  %-5s %-28s %s\n", ok ? "ok" : "FAIL", what, detail.c_str());
    if (!ok) g_fail++;
}
std::string fmt(const char* f, ...)
{
    char buf[512];
    va_list ap;
    va_start(ap, f);
    vsnprintf(buf, sizeof buf, f, ap);
    va_end(ap);
    return buf;
}

// ---- freefall: the adapter's stepping against the same discrete recurrence --------------------------------------
void test_freefall(float fps)
{
    Sim s;
    make_world(s, 512);
    NewtonBody* b = add_capsule(s, 0, 0, 50, false);
    // expected: per update h, v += -g h; v *= 1 - c/50 (Newton's per-update damping); z += v h (Jolt: symplectic Euler)
    double z = 50, v = 0;
    float dt = 1.0f / fps;
    double t = 0;
    while (t < 1.0 - 1e-6) {
        float left = dt, step = 0.018f * (dt > 0.075f ? 1.5f : 1.0f);
        while (left > 1e-4f) {
            float sub = std::min(left, step);
            left -= sub;
            double h = std::min(std::max(sub, 0.001f), 1.0f / 60.0f);
            v += -kG * h;
            v *= 1.0 - kLinDamp / 50.0;
            z += v * h;
            t += h;
        }
        frame(s, dt);
    }
    float p[3];
    pos(b, p, nullptr);
    double fall = 50 - z, err = fabs(p[2] - z);
    verdict(err < 1e-3 * std::max(1.0, fall), "freefall 1 s", fmt("z %.4f, expected %.4f (fell %.3f m in %.3f s simulated)", p[2], z, fall, s.simTime));
    NewtonDestroy(s.w);
}

// ---- collide: two capsules head-on at 30 m/s, no gravity ------------------------------------------------------------
void test_collide(float fps)
{
    Sim s;
    make_world(s, 512);
    s.gravity = false;
    NewtonBody* a = add_capsule(s, -3, 0, 5, false);
    NewtonBody* b = add_capsule(s, 3, 0, 5, false);
    float va[3] = {30, 0, 0}, vb[3] = {-30, 0, 0};
    NewtonBodySetVelocity(a, va);
    NewtonBodySetVelocity(b, vb);
    run_for(s, fps, 0.5);
    float pa[3], pb[3], ua[3], ub[3];
    pos(a, pa, nullptr);
    pos(b, pb, nullptr);
    NewtonBodyGetVelocity(a, ua);
    NewtonBodyGetVelocity(b, ub);
    bool passed = pa[0] < pb[0];
    double p = ua[0] + ub[0], rel = ub[0] - ua[0];
    verdict(passed, "collide: no tunnelling", fmt("x %.3f | %.3f", pa[0], pb[0]));
    verdict(fabs(p) < 0.5, "collide: momentum", fmt("sum of vx %.3f (was 0)", p));
    verdict(rel > 5.0, "collide: they separate", fmt("separating at %.2f m/s (approach 60, restitution 0.5)", rel));
    NewtonDestroy(s.w);
}

// ---- floor: a capsule driven into the ground at 30 m/s ------------------------------------------------------------
void test_floor(float fps)
{
    Sim s;
    make_world(s, 512);
    add_ground(s, 50);
    NewtonBody* b = add_capsule(s, 0, 0, 3, false);
    float v[3] = {0, 0, -30};
    NewtonBodySetVelocity(b, v);
    run_for(s, fps, 2.0);
    float p[3];
    pos(b, p, nullptr);
    verdict(p[2] > kR - 0.03f, "floor at 30 m/s", fmt("rests at z %.3f (radius %.2f, ground 0)", p[2], kR));
    NewtonDestroy(s.w);
}

// ---- pile -----------------------------------------------------------------------------------------------------------
double seg_seg_dist(const float* p1, const float* q1, const float* p2, const float* q2)
{
    // closest points of segments p1q1 and p2q2 (Ericson, Real-Time Collision Detection 5.1.9)
    double d1[3], d2[3], r[3];
    for (int i = 0; i < 3; i++) { d1[i] = q1[i] - p1[i]; d2[i] = q2[i] - p2[i]; r[i] = p1[i] - p2[i]; }
    auto dot = [](const double* a, const double* b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; };
    double a = dot(d1, d1), e = dot(d2, d2), f = dot(d2, r), sN, tN;
    double c = dot(d1, r), bb = dot(d1, d2), den = a * e - bb * bb;
    sN = den > 1e-12 ? std::clamp((bb * f - c * e) / den, 0.0, 1.0) : 0.0;
    tN = (bb * sN + f) / e;
    if (tN < 0) { tN = 0; sN = std::clamp(-c / a, 0.0, 1.0); }
    else if (tN > 1) { tN = 1; sN = std::clamp((bb - c) / a, 0.0, 1.0); }
    double dd = 0;
    for (int i = 0; i < 3; i++) { double x = (p1[i] + d1[i] * sN) - (p2[i] + d2[i] * tN); dd += x * x; }
    return sqrt(dd);
}

void test_pile(long n, float fps, double seconds)
{
    Sim s;
    make_world(s, (unsigned)(n + 16));
    // 4 layers, each a square grid at 0.6 m spacing, every layer shifted by 0.3 m and turned 90 degrees, 0.45 m apart
    long per = (n + 3) / 4;
    int side = (int)ceil(sqrt((double)per));
    float span = side * 0.6f;
    add_ground(s, span * 0.5f + 20.0f);
    unsigned rng = 12345;
    auto jitter = [&]() { rng = rng * 1664525u + 1013904223u; return ((rng >> 8) & 0xffff) / 65535.0f * 0.02f - 0.01f; };
    long made = 0;
    for (int layer = 0; layer < 4 && made < n; layer++)
        for (int i = 0; i < side && made < n; i++)
            for (int j = 0; j < side && made < n; j++, made++) {
                float off = (layer & 1) ? 0.3f : 0.0f;
                add_capsule(s, -span * 0.5f + i * 0.6f + off + jitter(), -span * 0.5f + j * 0.6f + off + jitter(),
                            0.4f + layer * 0.45f, layer & 1);
            }
    run_for(s, fps, seconds);

    // read back
    std::vector<float> P(n * 3), A(n * 3);
    long nan = 0, below = 0, through = 0, moving = 0, awake = 0, fast = 0;
    double zsum = 0, vmax = 0, wmaxv = 0;
    for (long i = 0; i < n; i++) {
        pos(s.bodies[i], &P[i * 3], &A[i * 3]);
        float v[3];
        NewtonBodyGetVelocity(s.bodies[i], v);
        if (!std::isfinite(P[i * 3]) || !std::isfinite(P[i * 3 + 1]) || !std::isfinite(P[i * 3 + 2])) { nan++; continue; }
        float z = P[i * 3 + 2];
        // the lowest point of the capsule: its axis may be tilted
        float low = z - fabsf(A[i * 3 + 2]) * kHalfCyl - kR;
        if (low < -0.03f) below++;
        if (z < -0.5f) through++;
        float sp = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
        if (sp > 0.05f) moving++;
        if (sp > 1.5f) fast++;     // a capsule rolling on its side keeps ~0.5-1 m/s for seconds (no rolling resistance)
        vmax = std::max(vmax, (double)sp);
        if (NewtonBodyGetSleepingState(s.bodies[i])) awake++;
        zsum += z;
    }
    // deepest capsule-capsule overlap, through a hash grid of the centres (cell 0.6 m > the longest reach 0.5 m)
    std::unordered_map<long long, std::vector<long>> grid;
    grid.reserve(n * 2);
    auto key = [](int x, int y, int z) { return ((long long)(x + 100000) << 40) ^ ((long long)(y + 100000) << 20) ^ (long long)(z + 1000); };
    auto cell = [](float v) { return (int)floor(v / 0.6f); };
    for (long i = 0; i < n; i++) grid[key(cell(P[i * 3]), cell(P[i * 3 + 1]), cell(P[i * 3 + 2]))].push_back(i);
    double worst = 0;
    long deep = 0;
    for (long i = 0; i < n; i++) {
        float p1[3], q1[3];
        for (int k = 0; k < 3; k++) { p1[k] = P[i * 3 + k] - A[i * 3 + k] * kHalfCyl; q1[k] = P[i * 3 + k] + A[i * 3 + k] * kHalfCyl; }
        int cx = cell(P[i * 3]), cy = cell(P[i * 3 + 1]), cz = cell(P[i * 3 + 2]);
        for (int dx = -1; dx <= 1; dx++)
            for (int dy = -1; dy <= 1; dy++)
                for (int dz = -1; dz <= 1; dz++) {
                    auto it = grid.find(key(cx + dx, cy + dy, cz + dz));
                    if (it == grid.end()) continue;
                    for (long j : it->second) {
                        if (j <= i) continue;
                        float p2[3], q2[3];
                        for (int k = 0; k < 3; k++) { p2[k] = P[j * 3 + k] - A[j * 3 + k] * kHalfCyl; q2[k] = P[j * 3 + k] + A[j * 3 + k] * kHalfCyl; }
                        double pen = 2 * kR - seg_seg_dist(p1, q1, p2, q2);
                        if (pen > worst) worst = pen;
                        if (pen > 0.04) deep++;
                    }
                }
    }
    unsigned err = mbp_newton_update_errors(s.w);
    printf("  pile %-8ld fps %-4g updates %-5ld  %.3f ms/update (worst %.1f)  %.2fx real time\n", n, fps, s.updates,
           s.wall * 1000.0 / std::max(1L, s.updates), s.worstUpdate, s.simTime / std::max(1e-9, s.wall));
    verdict(nan == 0, "pile: finite", fmt("%ld non-finite", nan));
    verdict(through == 0, "pile: none through the ground", fmt("%ld below z -0.5", through));
    verdict(below == 0, "pile: none sunk into it", fmt("%ld lower than 3 cm under the ground", below));
    // Jolt lets contacts sink up to its penetration slop (2 cm) by design, and the adapter runs 1.53's 6 iterations with
    // one position iteration (NewtonSetSolverModel: what matched the traced ragdolls best), which at 1/60 s steps leaves
    // up to ~4 cm in a pile (3.7 cm measured; 2.2 cm at 100 fps). Deeper than 4 cm is a failure
    verdict(deep == 0, "pile: overlaps", fmt("%ld pairs deeper than 4 cm (deepest %.1f cm, radius %.0f cm)", deep, worst * 100, kR * 100));
    // capsules on their side may still roll slowly (no rolling resistance in Newton or Jolt, only Newton's weak angular
    // damping); jitter or an explosion shows as speed
    verdict(fast == 0, "pile: calm", fmt("%ld faster than 1.5 m/s after %.1f s (%ld of %ld above 5 cm/s)", fast, s.simTime, moving, n));
    verdict(err == 0, "pile: no Jolt overflow", fmt("error bits %x", err));
    printf("        mean centre height %.3f m; awake %ld, faster than 1.5 m/s %ld, fastest %.2f m/s\n", zsum / std::max(1L, n - nan),
           awake, fast, vmax);
    NewtonDestroy(s.w);
}

} // namespace

int main(int argc, char** argv)
{
    std::vector<long> piles;
    std::vector<float> fpss;
    double seconds = 4.0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pile") && i + 1 < argc) piles.push_back(atol(argv[++i]));
        else if (!strcmp(argv[i], "--fps") && i + 1 < argc) fpss.push_back((float)atof(argv[++i]));
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);
        else if (!strcmp(argv[i], "--quick")) { piles = {100, 1000}; seconds = 3.0; }
        else { fprintf(stderr, "usage: %s [--pile N ...] [--fps F ...] [--seconds S] [--quick]\n", argv[0]); return 2; }
    }
    if (piles.empty()) piles = {100, 1000, 10000, 100000};
    if (fpss.empty()) fpss = {100, 10, 1};
    for (float f : fpss) {
        printf("== %g fps\n", f);
        test_freefall(f);
        test_collide(f);
        test_floor(f);
        for (long n : piles) {
            test_pile(n, f, seconds);
            fflush(stdout);
        }
    }
    printf(g_fail ? "%d check(s) FAILED\n" : "all checks passed\n", g_fail);
    return g_fail ? 1 : 0;
}
