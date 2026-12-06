// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2026 FreeCAD Contributors                               *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation; either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <unordered_map>
#include <utility>
#include <vector>

#include "SectionMeshSlicer.h"

namespace Gui
{

namespace
{

struct Vec2
{
    double x {0.0};
    double y {0.0};
};

struct Seg2
{
    Vec2 p0;
    Vec2 p1;
};

struct GridKey
{
    int64_t ix {0};
    int64_t iy {0};

    bool operator==(const GridKey& other) const
    {
        return ix == other.ix && iy == other.iy;
    }
};

struct GridKeyHash
{
    std::size_t operator()(const GridKey& k) const noexcept
    {
        const uint64_t a = static_cast<uint64_t>(k.ix) * 0x9e3779b97f4a7c15ULL;
        const uint64_t b = static_cast<uint64_t>(k.iy) * 0xbf58476d1ce4e5b9ULL;
        return static_cast<std::size_t>(a ^ (b >> 17) ^ (b << 13));
    }
};

double cross2(const Vec2& a, const Vec2& b, const Vec2& c)
{
    return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
}

double dist2(const Vec2& a, const Vec2& b)
{
    const double dx = a.x - b.x;
    const double dy = a.y - b.y;
    return dx * dx + dy * dy;
}

double signedPolygonArea(const std::vector<Vec2>& poly)
{
    if (poly.size() < 3) {
        return 0.0;
    }
    double sum = 0.0;
    for (std::size_t i = 0; i < poly.size(); ++i) {
        const Vec2& p = poly[i];
        const Vec2& q = poly[(i + 1) % poly.size()];
        sum += p.x * q.y - q.x * p.y;
    }
    return 0.5 * sum;
}

bool pointInPolygon(const Vec2& pt, const std::vector<Vec2>& poly)
{
    bool inside = false;
    const std::size_t n = poly.size();
    for (std::size_t i = 0, j = n - 1; i < n; j = i++) {
        const Vec2& pi = poly[i];
        const Vec2& pj = poly[j];
        const bool intersects = ((pi.y > pt.y) != (pj.y > pt.y))
            && (pt.x < (pj.x - pi.x) * (pt.y - pi.y) / ((pj.y - pi.y) + 1e-30) + pi.x);
        if (intersects) {
            inside = !inside;
        }
    }
    return inside;
}

bool pointInTriangle(const Vec2& p, const Vec2& a, const Vec2& b, const Vec2& c)
{
    constexpr double kEps = -1e-9;
    return cross2(a, b, p) >= kEps && cross2(b, c, p) >= kEps && cross2(c, a, p) >= kEps;
}

/// Remove nearly duplicate consecutive vertices and collinear spikes from a closed loop.
std::vector<Vec2> simplifyLoop(const std::vector<Vec2>& input, double eps)
{
    std::vector<Vec2> cleaned;
    cleaned.reserve(input.size());
    const double eps2 = eps * eps;
    for (const Vec2& pt : input) {
        if (cleaned.empty() || dist2(cleaned.back(), pt) > eps2) {
            cleaned.push_back(pt);
        }
    }
    while (cleaned.size() > 2 && dist2(cleaned.front(), cleaned.back()) <= eps2) {
        cleaned.pop_back();
    }
    if (cleaned.size() < 3) {
        return {};
    }

    // Remove collinear vertices
    std::vector<Vec2> out;
    out.reserve(cleaned.size());
    const std::size_t n = cleaned.size();
    for (std::size_t i = 0; i < n; ++i) {
        const Vec2& prev = cleaned[(i + n - 1) % n];
        const Vec2& curr = cleaned[i];
        const Vec2& next = cleaned[(i + 1) % n];
        const double len1 = std::sqrt(dist2(prev, curr));
        const double len2 = std::sqrt(dist2(curr, next));
        if (len1 <= eps || len2 <= eps) {
            continue;
        }
        const double area = std::abs(cross2(prev, curr, next));
        if (area > 1e-7 * len1 * len2) {
            out.push_back(curr);
        }
    }
    return out.size() >= 3 ? out : cleaned;
}

/// Stitch unordered 2D segments into closed loops via spatial hashing.
std::vector<std::vector<Vec2>> stitchLoops(const std::vector<Seg2>& segments, double snapTol)
{
    if (segments.empty()) {
        return {};
    }

    const double invTol = 1.0 / std::max(snapTol, 1e-6);
    auto toKey = [invTol](const Vec2& p) -> GridKey {
        return GridKey {
            static_cast<int64_t>(std::llround(p.x * invTol)),
            static_cast<int64_t>(std::llround(p.y * invTol))
        };
    };

    std::unordered_map<GridKey, int, GridKeyHash> vertexMap;
    std::vector<Vec2> vertices;
    std::vector<int> vertexCounts;

    auto internVertex = [&](const Vec2& p) -> int {
        const GridKey key = toKey(p);
        auto it = vertexMap.find(key);
        if (it != vertexMap.end()) {
            const int idx = it->second;
            const int c = ++vertexCounts[idx];
            vertices[idx].x += (p.x - vertices[idx].x) / static_cast<double>(c);
            vertices[idx].y += (p.y - vertices[idx].y) / static_cast<double>(c);
            return idx;
        }
        const int idx = static_cast<int>(vertices.size());
        vertexMap.emplace(key, idx);
        vertices.push_back(p);
        vertexCounts.push_back(1);
        return idx;
    };

    struct Edge
    {
        int u {0};
        int v {0};
        bool used {false};
    };

    std::vector<Edge> edges;
    edges.reserve(segments.size());
    std::vector<std::vector<int>> adj;

    for (const Seg2& s : segments) {
        const int u = internVertex(s.p0);
        const int v = internVertex(s.p1);
        if (u == v) {
            continue;
        }
        if (adj.size() < vertices.size()) {
            adj.resize(vertices.size());
        }
        const int eid = static_cast<int>(edges.size());
        edges.push_back(Edge {u, v, false});
        adj[u].push_back(eid);
        adj[v].push_back(eid);
    }

    std::vector<std::vector<Vec2>> loops;
    for (std::size_t i = 0; i < edges.size(); ++i) {
        if (edges[i].used) {
            continue;
        }
        edges[i].used = true;
        const int startV = edges[i].u;
        int currV = edges[i].v;
        std::vector<int> chain {startV, currV};

        const std::size_t maxSteps = edges.size() + 2;
        for (std::size_t step = 0; step < maxSteps && currV != startV; ++step) {
            int nextEdge = -1;
            int nextV = -1;
            for (int eid : adj[currV]) {
                if (!edges[eid].used) {
                    nextEdge = eid;
                    nextV = (edges[eid].u == currV) ? edges[eid].v : edges[eid].u;
                    break;
                }
            }
            if (nextEdge < 0) {
                break;
            }
            edges[nextEdge].used = true;
            currV = nextV;
            if (currV != startV) {
                chain.push_back(currV);
            }
        }

        // Accept closed chains (or nearly closed chains within small tolerance)
        const bool closed = (currV == startV)
            || (chain.size() >= 3
                && dist2(vertices[chain.front()], vertices[chain.back()])
                    <= (snapTol * 8.0) * (snapTol * 8.0));
        if (closed && chain.size() >= 3) {
            std::vector<Vec2> pts;
            pts.reserve(chain.size());
            for (int idx : chain) {
                pts.push_back(vertices[idx]);
            }
            auto simplified = simplifyLoop(pts, snapTol * 0.5);
            if (simplified.size() >= 3 && std::abs(signedPolygonArea(simplified)) > snapTol * snapTol) {
                loops.push_back(std::move(simplified));
            }
        }
    }

    return loops;
}

bool segmentsProperlyIntersect(const Vec2& a, const Vec2& b, const Vec2& c, const Vec2& d)
{
    constexpr double kEps = 1e-9;
    if (dist2(a, c) <= kEps || dist2(a, d) <= kEps || dist2(b, c) <= kEps || dist2(b, d) <= kEps) {
        return false;
    }
    const double d1 = cross2(c, d, a);
    const double d2 = cross2(c, d, b);
    const double d3 = cross2(a, b, c);
    const double d4 = cross2(a, b, d);
    return ((d1 > kEps && d2 < -kEps) || (d1 < -kEps && d2 > kEps))
        && ((d3 > kEps && d4 < -kEps) || (d3 < -kEps && d4 > kEps));
}

/// Merge a clockwise hole loop into a counter-clockwise outer polygon via a visible bridge.
std::vector<Vec2> mergeHoleIntoOuter(const std::vector<Vec2>& outer, const std::vector<Vec2>& hole)
{
    if (outer.size() < 3 || hole.size() < 3) {
        return outer;
    }

    // Pick rightmost vertex of the hole
    std::size_t holeIdx = 0;
    for (std::size_t i = 1; i < hole.size(); ++i) {
        if (hole[i].x > hole[holeIdx].x
            || (hole[i].x == hole[holeIdx].x && hole[i].y > hole[holeIdx].y)) {
            holeIdx = i;
        }
    }
    const Vec2& m = hole[holeIdx];

    auto isVisibleBridge = [&](std::size_t outerIdx) {
        const Vec2& v = outer[outerIdx];
        for (std::size_t i = 0; i < outer.size(); ++i) {
            const Vec2& p0 = outer[i];
            const Vec2& p1 = outer[(i + 1) % outer.size()];
            if (segmentsProperlyIntersect(m, v, p0, p1)) {
                return false;
            }
        }
        for (std::size_t i = 0; i < hole.size(); ++i) {
            const Vec2& p0 = hole[i];
            const Vec2& p1 = hole[(i + 1) % hole.size()];
            if (segmentsProperlyIntersect(m, v, p0, p1)) {
                return false;
            }
        }
        return true;
    };

    // Find closest visible outer vertex (preferring vertices to the right of m)
    std::size_t bestOuter = 0;
    double bestScore = std::numeric_limits<double>::max();
    for (std::size_t i = 0; i < outer.size(); ++i) {
        const Vec2& v = outer[i];
        const double d = dist2(m, v);
        const double visPenalty = isVisibleBridge(i) ? 0.0 : 1e12;
        const double sidePenalty = (v.x < m.x) ? 1e6 : 0.0;
        const double score = d + sidePenalty + visPenalty;
        if (score < bestScore) {
            bestScore = score;
            bestOuter = i;
        }
    }

    std::vector<Vec2> merged;
    merged.reserve(outer.size() + hole.size() + 2);
    for (std::size_t i = 0; i <= bestOuter; ++i) {
        merged.push_back(outer[i]);
    }
    for (std::size_t k = 0; k < hole.size(); ++k) {
        merged.push_back(hole[(holeIdx + k) % hole.size()]);
    }
    merged.push_back(hole[holeIdx]);
    merged.push_back(outer[bestOuter]);
    for (std::size_t i = bestOuter + 1; i < outer.size(); ++i) {
        merged.push_back(outer[i]);
    }
    return merged;
}

/// Simple ear-clipping triangulation of a CCW 2D polygon; outputs index triples into poly.
std::vector<std::array<int, 3>> triangulatePolygonCCW(const std::vector<Vec2>& poly)
{
    std::vector<std::array<int, 3>> tris;
    const int n = static_cast<int>(poly.size());
    if (n < 3) {
        return tris;
    }

    std::vector<int> idx(n);
    for (int i = 0; i < n; ++i) {
        idx[i] = i;
    }

    constexpr double kCoincidentSq = 1e-12;
    int guard = n * n + 16;
    while (idx.size() > 3 && guard-- > 0) {
        bool earFound = false;
        const std::size_t m = idx.size();
        for (std::size_t i = 0; i < m; ++i) {
            const int iPrev = idx[(i + m - 1) % m];
            const int iCurr = idx[i];
            const int iNext = idx[(i + 1) % m];

            const Vec2& a = poly[iPrev];
            const Vec2& b = poly[iCurr];
            const Vec2& c = poly[iNext];
            if (cross2(a, b, c) <= 1e-10) {
                continue;
            }

            bool containsOther = false;
            for (std::size_t j = 0; j < m; ++j) {
                const int testIdx = idx[j];
                if (testIdx == iPrev || testIdx == iCurr || testIdx == iNext) {
                    continue;
                }
                const Vec2& pt = poly[testIdx];
                // Coincident vertices from hole bridges must not block ears sharing that corner
                if (dist2(pt, a) <= kCoincidentSq || dist2(pt, b) <= kCoincidentSq
                    || dist2(pt, c) <= kCoincidentSq) {
                    continue;
                }
                if (pointInTriangle(pt, a, b, c)) {
                    containsOther = true;
                    break;
                }
            }
            if (!containsOther) {
                tris.push_back({iPrev, iCurr, iNext});
                idx.erase(idx.begin() + static_cast<std::ptrdiff_t>(i));
                earFound = true;
                break;
            }
        }
        if (!earFound) {
            // Remove degenerate zero-area/duplicate bridge corner first if present
            bool droppedDegenerate = false;
            for (std::size_t i = 0; i < m; ++i) {
                const int iPrev = idx[(i + m - 1) % m];
                const int iCurr = idx[i];
                const int iNext = idx[(i + 1) % m];
                if (std::abs(cross2(poly[iPrev], poly[iCurr], poly[iNext])) <= 1e-10) {
                    idx.erase(idx.begin() + static_cast<std::ptrdiff_t>(i));
                    droppedDegenerate = true;
                    break;
                }
            }
            if (!droppedDegenerate) {
                const int i0 = idx[0];
                const int i1 = idx[1];
                const int i2 = idx[2];
                if (cross2(poly[i0], poly[i1], poly[i2]) > 1e-10) {
                    tris.push_back({i0, i1, i2});
                }
                idx.erase(idx.begin() + 1);
            }
        }
    }
    if (idx.size() == 3 && cross2(poly[idx[0]], poly[idx[1]], poly[idx[2]]) > 1e-10) {
        tris.push_back({idx[0], idx[1], idx[2]});
    }
    return tris;
}

/// Generate diagonal hatch line segments clipped by even-odd rule across all loops.
std::vector<std::pair<Vec2, Vec2>> generateHatchSegments(
    const std::vector<std::vector<Vec2>>& loops,
    float spacing,
    float angleDeg
)
{
    std::vector<std::pair<Vec2, Vec2>> out;
    if (loops.empty() || spacing <= 1e-5f) {
        return out;
    }

    constexpr double kPi = 3.14159265358979323846;
    const double rad = static_cast<double>(angleDeg) * kPi / 180.0;
    const double c = std::cos(rad);
    const double s = std::sin(rad);

    auto toRot = [c, s](const Vec2& p) -> Vec2 {
        return Vec2 {p.x * c + p.y * s, -p.x * s + p.y * c};
    };
    auto fromRot = [c, s](const Vec2& p) -> Vec2 {
        return Vec2 {p.x * c - p.y * s, p.x * s + p.y * c};
    };

    double minY = std::numeric_limits<double>::max();
    double maxY = std::numeric_limits<double>::lowest();
    std::vector<std::vector<Vec2>> rotLoops;
    rotLoops.reserve(loops.size());
    for (const auto& loop : loops) {
        std::vector<Vec2> rl;
        rl.reserve(loop.size());
        for (const Vec2& p : loop) {
            const Vec2 rp = toRot(p);
            minY = std::min(minY, rp.y);
            maxY = std::max(maxY, rp.y);
            rl.push_back(rp);
        }
        rotLoops.push_back(std::move(rl));
    }

    if (maxY - minY <= static_cast<double>(spacing) * 0.25) {
        return out;
    }

    // Clamp max scanlines so pathological zoom/size never stalls UI
    double step = static_cast<double>(spacing);
    const double span = maxY - minY;
    if (span / step > 140.0) {
        step = span / 140.0;
    }

    std::vector<double> xs;
    for (double y = minY + 0.5 * step; y < maxY; y += step) {
        xs.clear();
        for (const auto& rl : rotLoops) {
            const std::size_t n = rl.size();
            for (std::size_t i = 0; i < n; ++i) {
                const Vec2& a = rl[i];
                const Vec2& b = rl[(i + 1) % n];
                if ((a.y <= y && b.y > y) || (b.y <= y && a.y > y)) {
                    const double t = (y - a.y) / (b.y - a.y);
                    xs.push_back(a.x + t * (b.x - a.x));
                }
            }
        }
        std::sort(xs.begin(), xs.end());
        for (std::size_t i = 0; i + 1 < xs.size(); i += 2) {
            if (xs[i + 1] - xs[i] > step * 0.05) {
                out.emplace_back(fromRot(Vec2 {xs[i], y}), fromRot(Vec2 {xs[i + 1], y}));
            }
        }
    }
    return out;
}

}  // namespace

void SectionMeshSlicer::computePlaneBasis(const SbVec3f& unitNormal, SbVec3f& outU, SbVec3f& outV)
{
    SbVec3f n = unitNormal;
    if (n.length() < 1e-6f) {
        n.setValue(0.0f, 0.0f, 1.0f);
    }
    else {
        n.normalize();
    }

    const SbVec3f ref = (std::abs(n[2]) < 0.9f) ? SbVec3f(0.0f, 0.0f, 1.0f) : SbVec3f(1.0f, 0.0f, 0.0f);
    outU = ref.cross(n);
    outU.normalize();
    outV = n.cross(outU);
    outV.normalize();
}

SectionSliceResult SectionMeshSlicer::sliceGroup(
    const SectionMeshGroup& group,
    const SbVec3f& planeOrigin,
    const SbVec3f& planeNormal,
    float hatchSpacing,
    float capBias
)
{
    SectionSliceResult result;
    result.capColor = group.capColor;
    if (group.triangles.empty()) {
        return result;
    }

    SbVec3f n = planeNormal;
    if (n.length() < 1e-6f) {
        return result;
    }
    n.normalize();

    SbVec3f u;
    SbVec3f v;
    computePlaneBasis(n, u, v);

    auto project2D = [&](const SbVec3f& p) -> Vec2 {
        const SbVec3f d = p - planeOrigin;
        return Vec2 {static_cast<double>(d.dot(u)), static_cast<double>(d.dot(v))};
    };

    auto unproject3D = [&](const Vec2& pt, float bias) -> SbVec3f {
        return planeOrigin + u * static_cast<float>(pt.x) + v * static_cast<float>(pt.y) + n * bias;
    };

    std::vector<Seg2> segs;
    segs.reserve(group.triangles.size() / 4 + 16);

    double minU = std::numeric_limits<double>::max();
    double maxU = std::numeric_limits<double>::lowest();
    double minV = std::numeric_limits<double>::max();
    double maxV = std::numeric_limits<double>::lowest();

    for (const SectionTriangle& tri : group.triangles) {
        const SbVec3f pts[3] = {tri.a, tri.b, tri.c};
        const float d[3] = {
            (tri.a - planeOrigin).dot(n),
            (tri.b - planeOrigin).dot(n),
            (tri.c - planeOrigin).dot(n),
        };
        // Half-open classification (Simulation of Simplicity): treat d >= 0 as strictly above
        // and d < 0 as strictly below. Guarantees every triangle crosses 0 or exactly 2 edges
        // and eliminates duplicate segments when the plane passes directly through mesh edges/vertices.
        const bool above[3] = {d[0] >= 0.0f, d[1] >= 0.0f, d[2] >= 0.0f};
        if (above[0] == above[1] && above[1] == above[2]) {
            continue;
        }

        SbVec3f hits[2];
        int hitCount = 0;
        for (int e = 0; e < 3 && hitCount < 2; ++e) {
            const int eNext = (e + 1) % 3;
            if (above[e] != above[eNext]) {
                const float denom = d[e] - d[eNext];
                const float t = (std::abs(denom) > 1e-12f) ? (d[e] / denom) : 0.0f;
                hits[hitCount++] = pts[e] + (pts[eNext] - pts[e]) * t;
            }
        }

        if (hitCount == 2 && (hits[0] - hits[1]).sqrLength() > 1e-10f) {
            const Vec2 p0 = project2D(hits[0]);
            const Vec2 p1 = project2D(hits[1]);
            minU = std::min({minU, p0.x, p1.x});
            maxU = std::max({maxU, p0.x, p1.x});
            minV = std::min({minV, p0.y, p1.y});
            maxV = std::max({maxV, p0.y, p1.y});
            segs.push_back(Seg2 {p0, p1});
        }
    }

    if (segs.empty()) {
        return result;
    }

    const double diag = std::hypot(maxU - minU, maxV - minV);
    const double snapTol = std::max(1e-4, diag * 2e-5);
    const auto loops = stitchLoops(segs, snapTol);
    if (loops.empty()) {
        // Still emit raw outline segments if mesh wasn't watertight
        for (const Seg2& s : segs) {
            result.outlinePoints.push_back(unproject3D(s.p0, capBias * 1.5f));
            result.outlinePoints.push_back(unproject3D(s.p1, capBias * 1.5f));
            result.outlineVertexCounts.push_back(2);
        }
        return result;
    }

    // Emit crisp closed outline polylines slightly in front of the cap face
    for (const auto& loop : loops) {
        for (const Vec2& pt : loop) {
            result.outlinePoints.push_back(unproject3D(pt, capBias * 1.5f));
        }
        result.outlinePoints.push_back(unproject3D(loop.front(), capBias * 1.5f));
        result.outlineVertexCounts.push_back(static_cast<int32_t>(loop.size() + 1));
    }

    // Classify loop nesting depth (even depth = outer solid boundary, odd depth = hole)
    const std::size_t L = loops.size();
    std::vector<int> depth(L, 0);
    std::vector<int> parent(L, -1);
    std::vector<double> absArea(L, 0.0);
    for (std::size_t i = 0; i < L; ++i) {
        absArea[i] = std::abs(signedPolygonArea(loops[i]));
    }

    for (std::size_t i = 0; i < L; ++i) {
        double smallestParentArea = std::numeric_limits<double>::max();
        for (std::size_t j = 0; j < L; ++j) {
            if (i == j || absArea[j] <= absArea[i]) {
                continue;
            }
            if (pointInPolygon(loops[i].front(), loops[j])) {
                depth[i]++;
                if (absArea[j] < smallestParentArea) {
                    smallestParentArea = absArea[j];
                    parent[i] = static_cast<int>(j);
                }
            }
        }
    }

    // Triangulate each outer loop together with its immediate holes
    for (std::size_t i = 0; i < L; ++i) {
        if ((depth[i] % 2) != 0) {
            continue;
        }
        std::vector<Vec2> outer = loops[i];
        if (signedPolygonArea(outer) < 0.0) {
            std::reverse(outer.begin(), outer.end());
        }

        // Gather direct child holes sorted right-to-left by max X for clean bridge ordering
        std::vector<std::size_t> holeIds;
        for (std::size_t h = 0; h < L; ++h) {
            if (parent[h] == static_cast<int>(i) && (depth[h] % 2) == 1) {
                holeIds.push_back(h);
            }
        }
        std::sort(holeIds.begin(), holeIds.end(), [&](std::size_t a, std::size_t b) {
            double maxXa = std::numeric_limits<double>::lowest();
            double maxXb = std::numeric_limits<double>::lowest();
            for (const Vec2& p : loops[a]) {
                maxXa = std::max(maxXa, p.x);
            }
            for (const Vec2& p : loops[b]) {
                maxXb = std::max(maxXb, p.x);
            }
            return maxXa > maxXb;
        });

        for (std::size_t h : holeIds) {
            std::vector<Vec2> hole = loops[h];
            if (signedPolygonArea(hole) > 0.0) {
                std::reverse(hole.begin(), hole.end());
            }
            outer = mergeHoleIntoOuter(outer, hole);
        }

        const auto tris = triangulatePolygonCCW(outer);
        const int32_t baseIdx = static_cast<int32_t>(result.capVertices.size());
        for (const Vec2& pt : outer) {
            result.capVertices.push_back(unproject3D(pt, capBias));
        }
        for (const auto& t : tris) {
            result.capIndices.push_back(baseIdx + t[0]);
            result.capIndices.push_back(baseIdx + t[1]);
            result.capIndices.push_back(baseIdx + t[2]);
            result.capIndices.push_back(-1);
        }
    }

    // Optional diagonal hatch lines clipped against the exact 2D contours
    if (hatchSpacing > 1e-5f) {
        const auto hatch2D = generateHatchSegments(loops, hatchSpacing, group.hatchAngleDeg);
        result.hatchSegmentPoints.reserve(hatch2D.size() * 2);
        for (const auto& seg : hatch2D) {
            result.hatchSegmentPoints.push_back(unproject3D(seg.first, capBias * 1.35f));
            result.hatchSegmentPoints.push_back(unproject3D(seg.second, capBias * 1.35f));
        }
    }

    return result;
}

}  // namespace Gui
