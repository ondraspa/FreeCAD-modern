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
#include <cmath>
#include <cstdint>
#include <map>
#include <numbers>
#include <set>
#include <unordered_map>
#include <utility>

#include "ClosedContourBuilder.h"

namespace SketcherGui
{

namespace
{

constexpr double kVertexMergeEps = 1e-3;
constexpr double kParamSplitEps = 1e-5;
constexpr double kMinArea = 1e-4;
constexpr std::size_t kMaxRawSegments = 700;
constexpr int kCircleSegments = 48;

struct RawSeg
{
    Base::Vector2d a;
    Base::Vector2d b;
    double minX, maxX, minY, maxY;
};

double cross2d(const Base::Vector2d& a, const Base::Vector2d& b)
{
    return a.x * b.y - a.y * b.x;
}

double signedPolygonArea(const std::vector<Base::Vector2d>& poly)
{
    if (poly.size() < 3) {
        return 0.0;
    }
    double sum = 0.0;
    for (std::size_t i = 0; i < poly.size(); ++i) {
        const auto& p1 = poly[i];
        const auto& p2 = poly[(i + 1) % poly.size()];
        sum += p1.x * p2.y - p2.x * p1.y;
    }
    return 0.5 * sum;
}

void appendSegment(std::vector<RawSeg>& segs, const Base::Vector2d& a, const Base::Vector2d& b)
{
    if (segs.size() >= kMaxRawSegments) {
        return;
    }
    if ((b - a).Length() <= kVertexMergeEps) {
        return;
    }
    segs.push_back(RawSeg {
        a,
        b,
        std::min(a.x, b.x) - kVertexMergeEps,
        std::max(a.x, b.x) + kVertexMergeEps,
        std::min(a.y, b.y) - kVertexMergeEps,
        std::max(a.y, b.y) + kVertexMergeEps,
    });
}

bool pointInTriangle(
    const Base::Vector2d& p,
    const Base::Vector2d& a,
    const Base::Vector2d& b,
    const Base::Vector2d& c
)
{
    const double c1 = cross2d(b - a, p - a);
    const double c2 = cross2d(c - b, p - b);
    const double c3 = cross2d(a - c, p - c);
    constexpr double kEps = -1e-9;
    return c1 >= kEps && c2 >= kEps && c3 >= kEps;
}

bool segmentIntersectParams(const RawSeg& s1, const RawSeg& s2, double& outT, double& outU)
{
    if (s1.maxX < s2.minX || s2.maxX < s1.minX || s1.maxY < s2.minY || s2.maxY < s1.minY) {
        return false;
    }
    const Base::Vector2d r = s1.b - s1.a;
    const Base::Vector2d s = s2.b - s2.a;
    const double denom = cross2d(r, s);
    if (std::abs(denom) <= 1e-10) {
        return false;
    }
    const Base::Vector2d qp = s2.a - s1.a;
    const double t = cross2d(qp, s) / denom;
    const double u = cross2d(qp, r) / denom;
    if (t < -kParamSplitEps || t > 1.0 + kParamSplitEps || u < -kParamSplitEps
        || u > 1.0 + kParamSplitEps) {
        return false;
    }
    outT = std::clamp(t, 0.0, 1.0);
    outU = std::clamp(u, 0.0, 1.0);
    return true;
}

bool projectPointOnSegmentInterior(const Base::Vector2d& p, const RawSeg& s, double& outT)
{
    if (p.x < s.minX || p.x > s.maxX || p.y < s.minY || p.y > s.maxY) {
        return false;
    }
    const Base::Vector2d ab = s.b - s.a;
    const double len2 = ab.Sqr();
    if (len2 <= 1e-12) {
        return false;
    }
    const double t = ((p - s.a) * ab) / len2;
    if (t <= kParamSplitEps || t >= 1.0 - kParamSplitEps) {
        return false;
    }
    const Base::Vector2d proj = s.a + ab * t;
    if ((p - proj).Length() <= kVertexMergeEps) {
        outT = t;
        return true;
    }
    return false;
}

int findOrInsertVertex(std::vector<Base::Vector2d>& verts, const Base::Vector2d& p)
{
    const double eps2 = kVertexMergeEps * kVertexMergeEps;
    for (std::size_t i = 0; i < verts.size(); ++i) {
        if ((verts[i] - p).Sqr() <= eps2) {
            return static_cast<int>(i);
        }
    }
    verts.push_back(p);
    return static_cast<int>(verts.size() - 1);
}

Base::Vector2d sampleInteriorPoint(const ClosedContourRegion& region)
{
    if (!region.triangles.empty()) {
        const auto& tri = region.triangles.front();
        return (region.polygon[static_cast<std::size_t>(tri[0])]
                + region.polygon[static_cast<std::size_t>(tri[1])]
                + region.polygon[static_cast<std::size_t>(tri[2])])
            / 3.0;
    }
    Base::Vector2d c(0.0, 0.0);
    for (const auto& p : region.polygon) {
        c += p;
    }
    return region.polygon.empty() ? c : c / static_cast<double>(region.polygon.size());
}

}  // namespace

bool ClosedContourBuilder::pointInPolygon(
    const Base::Vector2d& pt,
    const std::vector<Base::Vector2d>& poly
)
{
    if (poly.size() < 3) {
        return false;
    }
    bool inside = false;
    const std::size_t n = poly.size();
    for (std::size_t i = 0, j = n - 1; i < n; j = i++) {
        const auto& pi = poly[i];
        const auto& pj = poly[j];
        const bool crossesY = ((pi.y > pt.y) != (pj.y > pt.y));
        if (crossesY) {
            const double xIntersect = (pj.x - pi.x) * (pt.y - pi.y) / (pj.y - pi.y) + pi.x;
            if (pt.x < xIntersect) {
                inside = !inside;
            }
        }
    }
    return inside;
}

std::vector<std::array<int, 3>> ClosedContourBuilder::triangulatePolygon(
    const std::vector<Base::Vector2d>& ccwPoly
)
{
    std::vector<std::array<int, 3>> tris;
    const int n = static_cast<int>(ccwPoly.size());
    if (n < 3) {
        return tris;
    }

    // Build working ring of original vertex indices, dropping nearly collinear duplicates
    std::vector<int> ring;
    ring.reserve(static_cast<std::size_t>(n));
    for (int i = 0; i < n; ++i) {
        ring.push_back(i);
    }

    tris.reserve(static_cast<std::size_t>(n - 2));
    int guard = n * n + 16;

    while (ring.size() > 3 && guard-- > 0) {
        bool earFound = false;
        const std::size_t m = ring.size();
        for (std::size_t i = 0; i < m; ++i) {
            const int iPrev = ring[(i + m - 1) % m];
            const int iCurr = ring[i];
            const int iNext = ring[(i + 1) % m];

            const Base::Vector2d& a = ccwPoly[static_cast<std::size_t>(iPrev)];
            const Base::Vector2d& b = ccwPoly[static_cast<std::size_t>(iCurr)];
            const Base::Vector2d& c = ccwPoly[static_cast<std::size_t>(iNext)];

            const double area2 = cross2d(b - a, c - a);
            if (area2 <= 1e-10) {
                continue;  // reflex or collinear vertex
            }

            bool containsOther = false;
            for (std::size_t j = 0; j < m; ++j) {
                const int idx = ring[j];
                if (idx == iPrev || idx == iCurr || idx == iNext) {
                    continue;
                }
                if (pointInTriangle(ccwPoly[static_cast<std::size_t>(idx)], a, b, c)) {
                    containsOther = true;
                    break;
                }
            }

            if (!containsOther) {
                tris.push_back({iPrev, iCurr, iNext});
                ring.erase(ring.begin() + static_cast<std::ptrdiff_t>(i));
                earFound = true;
                break;
            }
        }

        if (!earFound) {
            // Drop any strictly collinear vertex if stuck, otherwise stop gracefully
            bool pruned = false;
            for (std::size_t i = 0; i < ring.size(); ++i) {
                const int iPrev = ring[(i + ring.size() - 1) % ring.size()];
                const int iCurr = ring[i];
                const int iNext = ring[(i + 1) % ring.size()];
                const double area2 = cross2d(
                    ccwPoly[static_cast<std::size_t>(iCurr)]
                        - ccwPoly[static_cast<std::size_t>(iPrev)],
                    ccwPoly[static_cast<std::size_t>(iNext)]
                        - ccwPoly[static_cast<std::size_t>(iPrev)]
                );
                if (std::abs(area2) <= 1e-8) {
                    ring.erase(ring.begin() + static_cast<std::ptrdiff_t>(i));
                    pruned = true;
                    break;
                }
            }
            if (!pruned) {
                break;
            }
        }
    }

    if (ring.size() == 3) {
        const Base::Vector2d& a = ccwPoly[static_cast<std::size_t>(ring[0])];
        const Base::Vector2d& b = ccwPoly[static_cast<std::size_t>(ring[1])];
        const Base::Vector2d& c = ccwPoly[static_cast<std::size_t>(ring[2])];
        if (cross2d(b - a, c - a) > 1e-10) {
            tris.push_back({ring[0], ring[1], ring[2]});
        }
    }

    return tris;
}

namespace
{

void buildPlanarGraph(
    const ContourSceneInput& input,
    std::vector<Base::Vector2d>& verts,
    std::set<std::pair<int, int>>& uniqueEdges
)
{
    std::vector<RawSeg> rawSegs;
    rawSegs.reserve(input.lines.size() + input.circles.size() * kCircleSegments + input.arcs.size() * 16);

    for (const auto& ln : input.lines) {
        appendSegment(rawSegs, ln.start, ln.end);
    }

    for (const auto& circ : input.circles) {
        if (circ.radius <= kVertexMergeEps) {
            continue;
        }
        const double step = 2.0 * std::numbers::pi / static_cast<double>(kCircleSegments);
        Base::Vector2d prev(circ.center.x + circ.radius, circ.center.y);
        for (int i = 1; i <= kCircleSegments; ++i) {
            const double ang = (i == kCircleSegments) ? 0.0 : step * static_cast<double>(i);
            const Base::Vector2d cur(
                circ.center.x + circ.radius * std::cos(ang),
                circ.center.y + circ.radius * std::sin(ang)
            );
            appendSegment(rawSegs, prev, cur);
            prev = cur;
        }
    }

    for (const auto& arc : input.arcs) {
        if (arc.radius <= kVertexMergeEps) {
            continue;
        }
        double u = arc.startAngle;
        double v = arc.endAngle;
        while (v < u) {
            v += 2.0 * std::numbers::pi;
        }
        const double sweep = v - u;
        if (sweep <= 1e-5) {
            continue;
        }
        const int steps = std::clamp(
            static_cast<int>(std::ceil(sweep / (std::numbers::pi / 24.0))),
            4,
            kCircleSegments
        );
        Base::Vector2d prev(
            arc.center.x + arc.radius * std::cos(u),
            arc.center.y + arc.radius * std::sin(u)
        );
        for (int i = 1; i <= steps; ++i) {
            const double ang = u + sweep * static_cast<double>(i) / static_cast<double>(steps);
            const Base::Vector2d cur(
                arc.center.x + arc.radius * std::cos(ang),
                arc.center.y + arc.radius * std::sin(ang)
            );
            appendSegment(rawSegs, prev, cur);
            prev = cur;
        }
    }

    for (const auto& poly : input.polylines) {
        for (std::size_t i = 1; i < poly.size(); ++i) {
            appendSegment(rawSegs, poly[i - 1], poly[i]);
        }
    }

    if (rawSegs.empty()) {
        return;
    }

    // 1. Collect all pairwise intersection and T-junction split parameters on every segment
    const std::size_t segCount = rawSegs.size();
    std::vector<std::vector<double>> splitParams(segCount);
    for (std::size_t i = 0; i < segCount; ++i) {
        splitParams[i].push_back(0.0);
        splitParams[i].push_back(1.0);
    }

    for (std::size_t i = 0; i < segCount; ++i) {
        for (std::size_t j = i + 1; j < segCount; ++j) {
            double t = 0.0;
            double u = 0.0;
            if (segmentIntersectParams(rawSegs[i], rawSegs[j], t, u)) {
                if (t > kParamSplitEps && t < 1.0 - kParamSplitEps) {
                    splitParams[i].push_back(t);
                }
                if (u > kParamSplitEps && u < 1.0 - kParamSplitEps) {
                    splitParams[j].push_back(u);
                }
            }
            else {
                // Also handle collinear overlaps / T-junction endpoints landing on another segment
                double pt = 0.0;
                if (projectPointOnSegmentInterior(rawSegs[j].a, rawSegs[i], pt)) {
                    splitParams[i].push_back(pt);
                }
                if (projectPointOnSegmentInterior(rawSegs[j].b, rawSegs[i], pt)) {
                    splitParams[i].push_back(pt);
                }
                if (projectPointOnSegmentInterior(rawSegs[i].a, rawSegs[j], pt)) {
                    splitParams[j].push_back(pt);
                }
                if (projectPointOnSegmentInterior(rawSegs[i].b, rawSegs[j], pt)) {
                    splitParams[j].push_back(pt);
                }
            }
        }
    }

    // 2. Build planar graph (vertices + unique undirected edges)
    for (std::size_t i = 0; i < segCount; ++i) {
        auto& params = splitParams[i];
        std::sort(params.begin(), params.end());
        const Base::Vector2d dir = rawSegs[i].b - rawSegs[i].a;
        for (std::size_t k = 1; k < params.size(); ++k) {
            if (params[k] - params[k - 1] <= kParamSplitEps) {
                continue;
            }
            const Base::Vector2d p0 = rawSegs[i].a + dir * params[k - 1];
            const Base::Vector2d p1 = rawSegs[i].a + dir * params[k];
            const int v0 = findOrInsertVertex(verts, p0);
            const int v1 = findOrInsertVertex(verts, p1);
            if (v0 != v1) {
                uniqueEdges.insert({std::min(v0, v1), std::max(v0, v1)});
            }
        }
    }
}

}  // namespace

SketchTopologyDiagnostics ClosedContourBuilder::analyzeTopology(
    const ContourSceneInput& input,
    double gapTolerance
)
{
    SketchTopologyDiagnostics diag;
    std::vector<Base::Vector2d> verts;
    std::set<std::pair<int, int>> uniqueEdges;
    buildPlanarGraph(input, verts, uniqueEdges);

    if (verts.empty() || uniqueEdges.empty()) {
        return diag;
    }

    std::vector<int> degree(verts.size(), 0);
    for (const auto& [u, v] : uniqueEdges) {
        degree[static_cast<std::size_t>(u)]++;
        degree[static_cast<std::size_t>(v)]++;
    }

    for (std::size_t v = 0; v < verts.size(); ++v) {
        if (degree[v] == 1) {
            diag.openEndpoints.push_back(verts[v]);
        }
        else if (degree[v] >= 3) {
            diag.tJunctions.push_back(verts[v]);
        }
    }

    // Greedily pair closest open endpoints within gapTolerance for 1-click Auto-Fix
    const std::size_t nOpen = diag.openEndpoints.size();
    if (nOpen >= 2 && gapTolerance > 0.0) {
        struct CandPair
        {
            std::size_t i;
            std::size_t j;
            double dist;
        };
        std::vector<CandPair> candidates;
        for (std::size_t i = 0; i < nOpen; ++i) {
            for (std::size_t j = i + 1; j < nOpen; ++j) {
                const double d = (diag.openEndpoints[i] - diag.openEndpoints[j]).Length();
                if (d > kVertexMergeEps && d <= gapTolerance) {
                    candidates.push_back(CandPair {i, j, d});
                }
            }
        }
        std::sort(candidates.begin(), candidates.end(), [](const CandPair& a, const CandPair& b) {
            return a.dist < b.dist;
        });
        std::vector<bool> matched(nOpen, false);
        for (const auto& c : candidates) {
            if (!matched[c.i] && !matched[c.j]) {
                matched[c.i] = true;
                matched[c.j] = true;
                diag.closeableGaps.push_back(
                    SketchGapPair {diag.openEndpoints[c.i], diag.openEndpoints[c.j], c.dist}
                );
            }
        }
    }

    return diag;
}

std::vector<ClosedContourRegion> ClosedContourBuilder::build(const ContourSceneInput& input)
{
    std::vector<Base::Vector2d> verts;
    std::set<std::pair<int, int>> uniqueEdges;
    buildPlanarGraph(input, verts, uniqueEdges);

    if (uniqueEdges.size() < 3) {
        return {};
    }

    // 3. Iteratively prune dead-end (degree <= 1) vertices so dangling lines never break face walks
    std::vector<std::set<int>> adj(verts.size());
    for (const auto& [u, v] : uniqueEdges) {
        adj[static_cast<std::size_t>(u)].insert(v);
        adj[static_cast<std::size_t>(v)].insert(u);
    }

    std::vector<int> pruneQueue;
    for (std::size_t v = 0; v < verts.size(); ++v) {
        if (adj[v].size() == 1) {
            pruneQueue.push_back(static_cast<int>(v));
        }
    }
    while (!pruneQueue.empty()) {
        const int v = pruneQueue.back();
        pruneQueue.pop_back();
        auto& nbrs = adj[static_cast<std::size_t>(v)];
        if (nbrs.size() != 1) {
            continue;
        }
        const int nb = *nbrs.begin();
        nbrs.clear();
        adj[static_cast<std::size_t>(nb)].erase(v);
        if (adj[static_cast<std::size_t>(nb)].size() == 1) {
            pruneQueue.push_back(nb);
        }
    }

    // 4. Build angle-sorted outgoing half-edges at every remaining vertex
    struct OutEdge
    {
        int to;
        double angle;
    };
    std::vector<std::vector<OutEdge>> sortedOut(verts.size());
    for (std::size_t u = 0; u < verts.size(); ++u) {
        for (int v : adj[u]) {
            const Base::Vector2d d = verts[static_cast<std::size_t>(v)] - verts[u];
            sortedOut[u].push_back(OutEdge {v, std::atan2(d.y, d.x)});
        }
        std::sort(sortedOut[u].begin(), sortedOut[u].end(), [](const OutEdge& a, const OutEdge& b) {
            return a.angle < b.angle;
        });
    }

    auto findNextEdge = [&](int prev, int curr) -> int {
        const auto& outs = sortedOut[static_cast<std::size_t>(curr)];
        if (outs.empty()) {
            return -1;
        }
        // Locate edge (curr -> prev) in CCW-sorted outgoing list, then step clockwise by 1
        // to trace minimal interior CCW bounded faces!
        for (std::size_t i = 0; i < outs.size(); ++i) {
            if (outs[i].to == prev) {
                const std::size_t nextIdx = (i + outs.size() - 1) % outs.size();
                return outs[nextIdx].to;
            }
        }
        return -1;
    };

    // 5. Walk all minimal planar faces
    auto edgeKey = [](int u, int v) -> std::uint64_t {
        return (static_cast<std::uint64_t>(static_cast<std::uint32_t>(u)) << 32)
            | static_cast<std::uint32_t>(v);
    };
    std::set<std::uint64_t> visitedHalfEdges;
    std::vector<ClosedContourRegion> regions;

    for (std::size_t uIdx = 0; uIdx < verts.size(); ++uIdx) {
        const int startU = static_cast<int>(uIdx);
        for (const auto& oe : sortedOut[uIdx]) {
            const int startV = oe.to;
            if (visitedHalfEdges.contains(edgeKey(startU, startV))) {
                continue;
            }

            std::vector<int> cycle;
            int prev = startU;
            int curr = startV;
            bool closed = false;
            const std::size_t maxSteps = verts.size() * 2 + 8;

            while (cycle.size() <= maxSteps) {
                if (!visitedHalfEdges.insert(edgeKey(prev, curr)).second) {
                    break;
                }
                cycle.push_back(prev);
                const int next = findNextEdge(prev, curr);
                if (next < 0) {
                    break;
                }
                prev = curr;
                curr = next;
                if (prev == startU && curr == startV) {
                    closed = true;
                    break;
                }
            }

            if (!closed || cycle.size() < 3) {
                continue;
            }

            std::vector<Base::Vector2d> poly;
            poly.reserve(cycle.size());
            for (int vid : cycle) {
                poly.push_back(verts[static_cast<std::size_t>(vid)]);
            }

            const double area = signedPolygonArea(poly);
            if (area <= kMinArea) {
                // Negative area = unbounded outer face; near-zero = degenerate sliver
                continue;
            }

            auto tris = triangulatePolygon(poly);
            if (tris.empty()) {
                continue;
            }

            ClosedContourRegion region;
            region.polygon = std::move(poly);
            region.triangles = std::move(tris);
            region.area = area;
            regions.push_back(std::move(region));
        }
    }

    // 6. Compute nesting depth for darker shading on nested / inner closed profiles
    for (std::size_t i = 0; i < regions.size(); ++i) {
        const Base::Vector2d probe = sampleInteriorPoint(regions[i]);
        int depth = 0;
        for (std::size_t j = 0; j < regions.size(); ++j) {
            if (i == j || regions[j].area <= regions[i].area + kMinArea) {
                continue;
            }
            if (pointInPolygon(probe, regions[j].polygon)) {
                ++depth;
            }
        }
        regions[i].nestingDepth = depth;
    }

    return regions;
}

}  // namespace SketcherGui
