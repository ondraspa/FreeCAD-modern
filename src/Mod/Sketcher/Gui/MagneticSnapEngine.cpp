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
#include <limits>
#include <numbers>

#include "MagneticSnapEngine.h"

using namespace SketcherGui;
using namespace Sketcher;

namespace
{

constexpr double kGeomEps = 1e-7;
constexpr double kGeomEpsSq = 1e-14;
constexpr double kSegmentHVAngleCaptureRad = 3.5 * std::numbers::pi / 180.0;
constexpr double kSegmentHVAngleReleaseRad = 5.5 * std::numbers::pi / 180.0;

constexpr std::size_t kMaxIntersectionLines = 80;
constexpr std::size_t kMaxIntersectionCircles = 32;

bool isPrimaryPointKind(SnapKind kind)
{
    return kind == SnapKind::Origin || kind == SnapKind::Endpoint || kind == SnapKind::Center;
}

bool isExcludedPoint(
    const std::vector<Sketcher::GeoElementId>& excluded,
    int geoId,
    Sketcher::PointPos posId
)
{
    for (const auto& item : excluded) {
        if (item.GeoId == geoId
            && (item.Pos == Sketcher::PointPos::none || item.Pos == posId)) {
            return true;
        }
    }
    return false;
}

bool isExcludedCurve(const std::vector<Sketcher::GeoElementId>& excluded, int geoId)
{
    for (const auto& item : excluded) {
        if (item.GeoId == geoId) {
            return true;
        }
    }
    return false;
}

double normalizeAngleNear(double angle, double startAngle)
{
    constexpr double kTwoPi = 2.0 * std::numbers::pi;
    while (angle < startAngle) {
        angle += kTwoPi;
    }
    while (angle >= startAngle + kTwoPi) {
        angle -= kTwoPi;
    }
    return angle;
}

Base::Vector2d arcMidPoint2d(const SnapCircle& arc)
{
    double u = arc.startAngle;
    double v = arc.endAngle;
    while (v < u) {
        v += 2.0 * std::numbers::pi;
    }
    const double mid = 0.5 * (u + v);
    return Base::Vector2d(
        arc.center.x + arc.radius * std::cos(mid),
        arc.center.y + arc.radius * std::sin(mid)
    );
}

bool isAngleInArcRange(double angle, double startAngle, double endAngle)
{
    double u = startAngle;
    double v = endAngle;
    while (v < u) {
        v += 2.0 * std::numbers::pi;
    }
    const double norm = normalizeAngleNear(angle, u);
    return norm <= v + 1e-6;
}

Base::Vector2d closestPointOnLineSegment(
    const Base::Vector2d& p,
    const Base::Vector2d& a,
    const Base::Vector2d& b,
    double& outT
)
{
    const Base::Vector2d ab = b - a;
    const double len2 = ab.Sqr();
    if (len2 <= kGeomEpsSq) {
        outT = 0.0;
        return a;
    }
    outT = std::clamp(((p - a) * ab) / len2, 0.0, 1.0);
    return a + ab * outT;
}

Base::Vector2d closestPointOnCircleOrArc(const Base::Vector2d& p, const SnapCircle& c)
{
    const Base::Vector2d d = p - c.center;
    const double len = d.Length();
    if (len <= kGeomEps) {
        return c.isArc ? c.startPoint : Base::Vector2d(c.center.x + c.radius, c.center.y);
    }
    const double ang = std::atan2(d.y, d.x);
    if (!c.isArc || isAngleInArcRange(ang, c.startAngle, c.endAngle)) {
        return Base::Vector2d(c.center.x + c.radius * std::cos(ang), c.center.y + c.radius * std::sin(ang));
    }
    const double dStart = (p - c.startPoint).Sqr();
    const double dEnd = (p - c.endPoint).Sqr();
    return dStart <= dEnd ? c.startPoint : c.endPoint;
}

bool intersectLineSegments(
    const SnapLineSegment& l1,
    const SnapLineSegment& l2,
    Base::Vector2d& outPt
)
{
    const Base::Vector2d r = l1.end - l1.start;
    const Base::Vector2d s = l2.end - l2.start;
    const double denom = r.x * s.y - r.y * s.x;
    if (std::abs(denom) <= 1e-9) {
        return false;
    }
    const Base::Vector2d qp = l2.start - l1.start;
    const double t = (qp.x * s.y - qp.y * s.x) / denom;
    const double u = (qp.x * r.y - qp.y * r.x) / denom;
    constexpr double kEps = 1e-4;
    if (t < -kEps || t > 1.0 + kEps || u < -kEps || u > 1.0 + kEps) {
        return false;
    }
    const bool tEndpoint = (t <= kEps || t >= 1.0 - kEps);
    const bool uEndpoint = (u <= kEps || u >= 1.0 - kEps);
    if (tEndpoint && uEndpoint) {
        return false;
    }
    outPt = l1.start + r * std::clamp(t, 0.0, 1.0);
    return true;
}

void intersectLineWithCircle(
    const SnapLineSegment& line,
    const SnapCircle& circle,
    std::vector<Base::Vector2d>& outPts
)
{
    const Base::Vector2d d = line.end - line.start;
    const double a = d.Sqr();
    if (a <= kGeomEpsSq || circle.radius <= kGeomEps) {
        return;
    }
    const Base::Vector2d f = line.start - circle.center;
    const double b = 2.0 * (f * d);
    const double c = f.Sqr() - circle.radius * circle.radius;
    double disc = b * b - 4.0 * a * c;
    if (disc < -1e-7) {
        return;
    }
    disc = std::max(0.0, disc);
    const double sqrtDisc = std::sqrt(disc);
    const double ts[2] = {(-b - sqrtDisc) / (2.0 * a), (-b + sqrtDisc) / (2.0 * a)};
    constexpr double kEps = 1e-4;
    for (int i = 0; i < 2; ++i) {
        if (i == 1 && std::abs(ts[1] - ts[0]) < 1e-6) {
            continue;
        }
        const double t = ts[i];
        if (t <= kEps || t >= 1.0 - kEps) {
            continue;
        }
        const Base::Vector2d pt = line.start + d * t;
        if (circle.isArc) {
            const double ang = std::atan2(pt.y - circle.center.y, pt.x - circle.center.x);
            if (!isAngleInArcRange(ang, circle.startAngle, circle.endAngle)) {
                continue;
            }
        }
        outPts.push_back(pt);
    }
}

}  // namespace

SnapResult MagneticSnapEngine::compute(
    Base::Vector2d inputPos,
    SnapType mask,
    const SnapSceneSnapshot& snapshot,
    StickySnapState& sticky
)
{
    SnapResult result;
    result.position = inputPos;

    const double scale = std::max(snapshot.scaleFactor, 1e-6);
    const double pointCapture = scale * kPointCaptureFactor;
    const double pointRelease = scale * kPointReleaseFactor;
    const double specialCapture = scale * kSpecialCaptureFactor;
    const double specialRelease = scale * kSpecialReleaseFactor;
    const double edgeCapture = scale * kEdgeCaptureFactor;
    const double edgeRelease = scale * kEdgeReleaseFactor;
    const double alignCapture = scale * kAlignCaptureFactor;
    const double alignRelease = scale * kAlignReleaseFactor;

    const bool allowPoint = (static_cast<int>(mask) & static_cast<int>(SnapType::Point)) != 0;
    const bool allowEdge = (static_cast<int>(mask) & static_cast<int>(SnapType::Edge)) != 0;

    struct AlignAnchor
    {
        Base::Vector2d pos;
        bool isSegmentStart = false;
    };
    std::vector<AlignAnchor> alignAnchors;
    alignAnchors.reserve(snapshot.lines.size() * 3 + snapshot.circles.size() * 3 + 4);
    if (snapshot.activeSegmentStart.has_value()) {
        alignAnchors.push_back(AlignAnchor {*snapshot.activeSegmentStart, true});
    }
    alignAnchors.push_back(AlignAnchor {Base::Vector2d(0.0, 0.0), false});

    // -------------------------------------------------------------------------
    // Tier 1: Key Points (Origin, Endpoints, Centers, Midpoints, Quadrants, Intersections)
    // -------------------------------------------------------------------------
    struct PointCandidate
    {
        SnapKind kind = SnapKind::None;
        int geoId = GeoEnum::GeoUndef;
        PointPos posId = PointPos::none;
        Base::Vector2d pos {0.0, 0.0};
        double dist = std::numeric_limits<double>::max();
        double score = std::numeric_limits<double>::max();
        double captureRadius = 0.0;
        double releaseRadius = 0.0;
    };

    PointCandidate bestPoint;
    PointCandidate stickyPointMatch;
    bool hasStickyPointMatch = false;

    auto considerPointCandidate = [&](SnapKind kind,
                                      int geoId,
                                      PointPos posId,
                                      const Base::Vector2d& pos) {
        const bool primary = isPrimaryPointKind(kind);
        const double capR = primary ? pointCapture : specialCapture;
        const double relR = primary ? pointRelease : specialRelease;
        const double dist = (inputPos - pos).Length();

        if (sticky.lockedKind == kind && sticky.lockedGeoId == geoId && sticky.lockedPosId == posId
            && (sticky.lockedPos - pos).Length() <= scale * 0.05 && dist <= relR) {
            if (!hasStickyPointMatch || dist < stickyPointMatch.dist) {
                hasStickyPointMatch = true;
                stickyPointMatch = PointCandidate {kind, geoId, posId, pos, dist, dist, capR, relR};
            }
        }

        if (dist > capR) {
            return;
        }
        const double score = primary ? dist * 0.82 : dist;
        if (score < bestPoint.score) {
            bestPoint = PointCandidate {kind, geoId, posId, pos, dist, score, capR, relR};
        }
    };

    if (allowPoint) {
        considerPointCandidate(
            SnapKind::Origin,
            Sketcher::GeoEnum::RtPnt,
            Sketcher::PointPos::start,
            Base::Vector2d(0.0, 0.0)
        );
    }

    for (const auto& line : snapshot.lines) {
        const bool skipStart = isExcludedPoint(snapshot.excludedDragged, line.geoId, PointPos::start);
        const bool skipEnd = isExcludedPoint(snapshot.excludedDragged, line.geoId, PointPos::end);
        const bool skipCurve = isExcludedCurve(snapshot.excludedDragged, line.geoId);

        if (!skipStart) {
            alignAnchors.push_back(AlignAnchor {line.start, false});
            if (allowPoint) {
                considerPointCandidate(SnapKind::Endpoint, line.geoId, PointPos::start, line.start);
            }
        }
        if (!skipEnd) {
            alignAnchors.push_back(AlignAnchor {line.end, false});
            if (allowPoint) {
                considerPointCandidate(SnapKind::Endpoint, line.geoId, PointPos::end, line.end);
            }
        }
        if (!skipCurve && (line.end - line.start).Length() > kGeomEps) {
            const Base::Vector2d mid = (line.start + line.end) * 0.5;
            alignAnchors.push_back(AlignAnchor {mid, false});
            if (allowPoint) {
                considerPointCandidate(SnapKind::Midpoint, line.geoId, PointPos::none, mid);
            }
        }
    }

    for (const auto& circle : snapshot.circles) {
        const bool skipCenter = isExcludedPoint(snapshot.excludedDragged, circle.geoId, PointPos::mid);
        const bool skipCurve = isExcludedCurve(snapshot.excludedDragged, circle.geoId);

        if (!skipCenter) {
            alignAnchors.push_back(AlignAnchor {circle.center, false});
            if (allowPoint) {
                considerPointCandidate(SnapKind::Center, circle.geoId, PointPos::mid, circle.center);
            }
        }

        if (circle.isArc) {
            if (!isExcludedPoint(snapshot.excludedDragged, circle.geoId, PointPos::start)) {
                alignAnchors.push_back(AlignAnchor {circle.startPoint, false});
                if (allowPoint) {
                    considerPointCandidate(
                        SnapKind::Endpoint,
                        circle.geoId,
                        PointPos::start,
                        circle.startPoint
                    );
                }
            }
            if (!isExcludedPoint(snapshot.excludedDragged, circle.geoId, PointPos::end)) {
                alignAnchors.push_back(AlignAnchor {circle.endPoint, false});
                if (allowPoint) {
                    considerPointCandidate(
                        SnapKind::Endpoint,
                        circle.geoId,
                        PointPos::end,
                        circle.endPoint
                    );
                }
            }
            if (!skipCurve && circle.radius > kGeomEps) {
                const Base::Vector2d arcMid = arcMidPoint2d(circle);
                alignAnchors.push_back(AlignAnchor {arcMid, false});
                if (allowPoint) {
                    considerPointCandidate(SnapKind::Midpoint, circle.geoId, PointPos::none, arcMid);
                }
            }
        }
        else if (!skipCurve && circle.radius > kGeomEps && allowPoint) {
            const Base::Vector2d quads[4] = {
                {circle.center.x + circle.radius, circle.center.y},
                {circle.center.x - circle.radius, circle.center.y},
                {circle.center.x, circle.center.y + circle.radius},
                {circle.center.x, circle.center.y - circle.radius},
            };
            for (const auto& q : quads) {
                considerPointCandidate(SnapKind::Quadrant, circle.geoId, PointPos::none, q);
            }
        }
    }

    for (const auto& ep : snapshot.extraPoints) {
        if (isExcludedPoint(snapshot.excludedDragged, ep.geoId, ep.posId)) {
            continue;
        }
        alignAnchors.push_back(AlignAnchor {ep.pos, false});
        if (allowPoint) {
            considerPointCandidate(ep.kind, ep.geoId, ep.posId, ep.pos);
        }
    }

    if (allowPoint) {
        const std::size_t lineCount = std::min(snapshot.lines.size(), kMaxIntersectionLines);
        const std::size_t circleCount = std::min(snapshot.circles.size(), kMaxIntersectionCircles);
        for (std::size_t i = 0; i < lineCount; ++i) {
            if (isExcludedCurve(snapshot.excludedDragged, snapshot.lines[i].geoId)) {
                continue;
            }
            for (std::size_t j = i + 1; j < lineCount; ++j) {
                if (isExcludedCurve(snapshot.excludedDragged, snapshot.lines[j].geoId)) {
                    continue;
                }
                Base::Vector2d ix;
                if (intersectLineSegments(snapshot.lines[i], snapshot.lines[j], ix)) {
                    considerPointCandidate(
                        SnapKind::Intersection,
                        snapshot.lines[i].geoId,
                        PointPos::none,
                        ix
                    );
                }
            }
            for (std::size_t c = 0; c < circleCount; ++c) {
                if (isExcludedCurve(snapshot.excludedDragged, snapshot.circles[c].geoId)) {
                    continue;
                }
                std::vector<Base::Vector2d> pts;
                intersectLineWithCircle(snapshot.lines[i], snapshot.circles[c], pts);
                for (const auto& ix : pts) {
                    considerPointCandidate(
                        SnapKind::Intersection,
                        snapshot.lines[i].geoId,
                        PointPos::none,
                        ix
                    );
                }
            }
        }
    }

    if (allowPoint) {
        const PointCandidate* winner = nullptr;
        if (hasStickyPointMatch) {
            const bool challengerBeatsSticky = (bestPoint.kind != SnapKind::None)
                && !(bestPoint.kind == stickyPointMatch.kind
                     && bestPoint.geoId == stickyPointMatch.geoId
                     && bestPoint.posId == stickyPointMatch.posId
                     && (bestPoint.pos - stickyPointMatch.pos).Length() <= scale * 0.05)
                && bestPoint.dist < bestPoint.captureRadius * 0.65
                && bestPoint.dist < stickyPointMatch.dist;
            winner = challengerBeatsSticky ? &bestPoint : &stickyPointMatch;
        }
        else if (bestPoint.kind != SnapKind::None) {
            winner = &bestPoint;
        }

        if (winner) {
            result.kind = winner->kind;
            result.geoId = winner->geoId;
            result.posId = winner->posId;
            result.position = winner->pos;
            result.snappedX = true;
            result.snappedY = true;
            result.markerPos = winner->pos;

            if (snapshot.activeSegmentStart.has_value()) {
                const Base::Vector2d& start = *snapshot.activeSegmentStart;
                const Base::Vector2d delta = winner->pos - start;
                if (delta.Length() > scale * 0.15
                    && (std::abs(delta.x) <= scale * 0.02 || std::abs(delta.y) <= scale * 0.02)) {
                    result.guideSegments.push_back(start);
                    result.guideSegments.push_back(winner->pos);
                }
            }

            sticky.lockedKind = winner->kind;
            sticky.lockedGeoId = winner->geoId;
            sticky.lockedPosId = winner->posId;
            sticky.lockedPos = winner->pos;
            sticky.lockedAlignX = false;
            sticky.lockedAlignY = false;
            return result;
        }
    }

    auto findBestAlignments = [&](const Base::Vector2d& queryPos,
                                  bool& outHasX,
                                  double& outX,
                                  Base::Vector2d& outAnchorX,
                                  bool& outXFromSeg,
                                  bool& outHasY,
                                  double& outY,
                                  Base::Vector2d& outAnchorY,
                                  bool& outYFromSeg) {
        outHasX = false;
        outHasY = false;
        outXFromSeg = false;
        outYFromSeg = false;

        double bestDx = alignCapture;
        double bestXPerp = std::numeric_limits<double>::max();
        double bestDy = alignCapture;
        double bestYPerp = std::numeric_limits<double>::max();

        if (snapshot.activeSegmentStart.has_value()) {
            const Base::Vector2d& start = *snapshot.activeSegmentStart;
            const Base::Vector2d delta = queryPos - start;
            const double len = delta.Length();
            if (len > scale * 0.18) {
                const double ang = std::abs(std::atan2(delta.y, delta.x));
                const double hAngTol = (sticky.lockedAlignY && sticky.alignYFromSegmentStart)
                    ? kSegmentHVAngleReleaseRad
                    : kSegmentHVAngleCaptureRad;
                const double vAngTol = (sticky.lockedAlignX && sticky.alignXFromSegmentStart)
                    ? kSegmentHVAngleReleaseRad
                    : kSegmentHVAngleCaptureRad;
                const double hDistTol = (sticky.lockedAlignY && sticky.alignYFromSegmentStart)
                    ? alignRelease
                    : alignCapture;
                const double vDistTol = (sticky.lockedAlignX && sticky.alignXFromSegmentStart)
                    ? alignRelease
                    : alignCapture;

                const double distFromH = std::min(ang, std::numbers::pi - ang);
                const double distFromV = std::abs(ang - std::numbers::pi * 0.5);
                const bool preferH = std::abs(delta.x) > std::abs(delta.y)
                    && std::abs(delta.x) > scale * 0.25;
                const bool preferV = std::abs(delta.y) > std::abs(delta.x)
                    && std::abs(delta.y) > scale * 0.25;

                if (preferH && (distFromH <= hAngTol || std::abs(delta.y) <= hDistTol)) {
                    outHasY = true;
                    outY = start.y;
                    outAnchorY = start;
                    outYFromSeg = true;
                    bestDy = std::min(bestDy, std::abs(delta.y));
                    bestYPerp = std::abs(delta.x);
                }
                else if (preferV && (distFromV <= vAngTol || std::abs(delta.x) <= vDistTol)) {
                    outHasX = true;
                    outX = start.x;
                    outAnchorX = start;
                    outXFromSeg = true;
                    bestDx = std::min(bestDx, std::abs(delta.x));
                    bestXPerp = std::abs(delta.y);
                }
            }
        }

        const bool keepStickyX = !outHasX && sticky.lockedAlignX
            && std::abs(queryPos.x - sticky.alignX) <= alignRelease;
        const bool keepStickyY = !outHasY && sticky.lockedAlignY
            && std::abs(queryPos.y - sticky.alignY) <= alignRelease;

        if (keepStickyX) {
            outHasX = true;
            outX = sticky.alignX;
            outAnchorX = sticky.alignAnchorX;
            outXFromSeg = sticky.alignXFromSegmentStart;
            bestDx = alignCapture * 0.55;
        }
        if (keepStickyY) {
            outHasY = true;
            outY = sticky.alignY;
            outAnchorY = sticky.alignAnchorY;
            outYFromSeg = sticky.alignYFromSegmentStart;
            bestDy = alignCapture * 0.55;
        }

        for (const auto& anchor : alignAnchors) {
            if (anchor.isSegmentStart) {
                continue;
            }
            if ((queryPos - anchor.pos).Length() <= scale * 0.05) {
                continue;
            }

            const double dx = std::abs(queryPos.x - anchor.pos.x);
            const double perpY = std::abs(queryPos.y - anchor.pos.y);
            if (!outXFromSeg) {
                const bool sameExistingX = outHasX && std::abs(anchor.pos.x - outX) < 1e-4;
                if (sameExistingX) {
                    if (perpY < bestXPerp) {
                        outAnchorX = anchor.pos;
                        bestXPerp = perpY;
                    }
                }
                else if (dx < bestDx) {
                    outHasX = true;
                    outX = anchor.pos.x;
                    outAnchorX = anchor.pos;
                    bestDx = dx;
                    bestXPerp = perpY;
                }
            }

            const double dy = std::abs(queryPos.y - anchor.pos.y);
            const double perpX = std::abs(queryPos.x - anchor.pos.x);
            if (!outYFromSeg) {
                const bool sameExistingY = outHasY && std::abs(anchor.pos.y - outY) < 1e-4;
                if (sameExistingY) {
                    if (perpX < bestYPerp) {
                        outAnchorY = anchor.pos;
                        bestYPerp = perpX;
                    }
                }
                else if (dy < bestDy) {
                    outHasY = true;
                    outY = anchor.pos.y;
                    outAnchorY = anchor.pos;
                    bestDy = dy;
                    bestYPerp = perpX;
                }
            }
        }
    };

    // -------------------------------------------------------------------------
    // Tier 2: Nearest Point on Curves / External Borders / Sketch Axes
    // -------------------------------------------------------------------------
    if (allowEdge) {
        struct EdgeCandidate
        {
            SnapKind kind = SnapKind::None;
            int geoId = GeoEnum::GeoUndef;
            Base::Vector2d pos {0.0, 0.0};
            double dist = std::numeric_limits<double>::max();
            int lineIndex = -1;
            int circleIndex = -1;
        };

        EdgeCandidate bestEdge;
        EdgeCandidate stickyEdgeMatch;
        bool hasStickyEdgeMatch = false;

        auto considerEdge = [&](SnapKind kind,
                                int geoId,
                                const Base::Vector2d& proj,
                                int lineIdx,
                                int circleIdx) {
            const double dist = (inputPos - proj).Length();
            const bool isSticky = (sticky.lockedKind == kind && sticky.lockedGeoId == geoId);
            if (isSticky && dist <= edgeRelease) {
                hasStickyEdgeMatch = true;
                stickyEdgeMatch = EdgeCandidate {kind, geoId, proj, dist, lineIdx, circleIdx};
            }
            if (dist <= edgeCapture && dist < bestEdge.dist) {
                bestEdge = EdgeCandidate {kind, geoId, proj, dist, lineIdx, circleIdx};
            }
        };

        for (std::size_t i = 0; i < snapshot.lines.size(); ++i) {
            const auto& line = snapshot.lines[i];
            if (isExcludedCurve(snapshot.excludedDragged, line.geoId)) {
                continue;
            }
            double t = 0.0;
            const Base::Vector2d proj = closestPointOnLineSegment(inputPos, line.start, line.end, t);
            considerEdge(SnapKind::Edge, line.geoId, proj, static_cast<int>(i), -1);
        }

        for (std::size_t i = 0; i < snapshot.circles.size(); ++i) {
            const auto& circle = snapshot.circles[i];
            if (isExcludedCurve(snapshot.excludedDragged, circle.geoId)
                || circle.radius <= kGeomEps) {
                continue;
            }
            const Base::Vector2d proj = closestPointOnCircleOrArc(inputPos, circle);
            considerEdge(SnapKind::Edge, circle.geoId, proj, -1, static_cast<int>(i));
        }

        considerEdge(
            SnapKind::Axis,
            Sketcher::GeoEnum::HAxis,
            Base::Vector2d(inputPos.x, 0.0),
            -1,
            -1
        );
        considerEdge(
            SnapKind::Axis,
            Sketcher::GeoEnum::VAxis,
            Base::Vector2d(0.0, inputPos.y),
            -1,
            -1
        );

        const EdgeCandidate* edgeWinner = nullptr;
        if (hasStickyEdgeMatch) {
            const bool challengerBeats = (bestEdge.kind != SnapKind::None)
                && (bestEdge.geoId != stickyEdgeMatch.geoId)
                && bestEdge.dist < edgeCapture * 0.55
                && bestEdge.dist < stickyEdgeMatch.dist;
            edgeWinner = challengerBeats ? &bestEdge : &stickyEdgeMatch;
        }
        else if (bestEdge.kind != SnapKind::None) {
            edgeWinner = &bestEdge;
        }

        if (edgeWinner) {
            Base::Vector2d snappedPos = edgeWinner->pos;
            result.kind = edgeWinner->kind;
            result.geoId = edgeWinner->geoId;
            result.posId = PointPos::none;

            if (edgeWinner->kind == SnapKind::Axis) {
                result.snappedX = (edgeWinner->geoId == Sketcher::GeoEnum::VAxis);
                result.snappedY = (edgeWinner->geoId == Sketcher::GeoEnum::HAxis);
            }
            else {
                result.snappedX = true;
                result.snappedY = true;
            }

            if (allowPoint) {
                bool hasX = false;
                bool hasY = false;
                bool xFromSeg = false;
                bool yFromSeg = false;
                double gx = 0.0;
                double gy = 0.0;
                Base::Vector2d ax, ay;
                findBestAlignments(inputPos, hasX, gx, ax, xFromSeg, hasY, gy, ay, yFromSeg);

                auto tryGuideIntersect = [&](bool verticalGuide, double coord, const Base::Vector2d& anchor) {
                    Base::Vector2d cand = snappedPos;
                    bool valid = false;
                    if (edgeWinner->kind == SnapKind::Axis) {
                        if (edgeWinner->geoId == Sketcher::GeoEnum::HAxis && verticalGuide) {
                            cand = Base::Vector2d(coord, 0.0);
                            valid = true;
                        }
                        else if (edgeWinner->geoId == Sketcher::GeoEnum::VAxis && !verticalGuide) {
                            cand = Base::Vector2d(0.0, coord);
                            valid = true;
                        }
                    }
                    else if (edgeWinner->lineIndex >= 0) {
                        const auto& ln = snapshot.lines[static_cast<std::size_t>(edgeWinner->lineIndex)];
                        const Base::Vector2d d = ln.end - ln.start;
                        if (verticalGuide && std::abs(d.x) > 1e-6) {
                            const double t = (coord - ln.start.x) / d.x;
                            if (t >= 0.0 && t <= 1.0) {
                                cand = ln.start + d * t;
                                valid = true;
                            }
                        }
                        else if (!verticalGuide && std::abs(d.y) > 1e-6) {
                            const double t = (coord - ln.start.y) / d.y;
                            if (t >= 0.0 && t <= 1.0) {
                                cand = ln.start + d * t;
                                valid = true;
                            }
                        }
                    }
                    else if (edgeWinner->circleIndex >= 0) {
                        const auto& circ
                            = snapshot.circles[static_cast<std::size_t>(edgeWinner->circleIndex)];
                        const double delta = verticalGuide ? (coord - circ.center.x)
                                                           : (coord - circ.center.y);
                        const double rem = circ.radius * circ.radius - delta * delta;
                        if (rem >= 0.0) {
                            const double root = std::sqrt(rem);
                            const Base::Vector2d c1 = verticalGuide
                                ? Base::Vector2d(coord, circ.center.y + root)
                                : Base::Vector2d(circ.center.x + root, coord);
                            const Base::Vector2d c2 = verticalGuide
                                ? Base::Vector2d(coord, circ.center.y - root)
                                : Base::Vector2d(circ.center.x - root, coord);
                            cand = ((c1 - inputPos).Sqr() <= (c2 - inputPos).Sqr()) ? c1 : c2;
                            if (!circ.isArc
                                || isAngleInArcRange(
                                    std::atan2(cand.y - circ.center.y, cand.x - circ.center.x),
                                    circ.startAngle,
                                    circ.endAngle
                                )) {
                                valid = true;
                            }
                        }
                    }

                    if (valid && (cand - inputPos).Length() <= edgeRelease * 1.15) {
                        snappedPos = cand;
                        result.snappedX = true;
                        result.snappedY = true;
                        result.guideSegments.push_back(anchor);
                        result.guideSegments.push_back(snappedPos);
                        return true;
                    }
                    return false;
                };

                bool appliedGuide = false;
                if (hasY && yFromSeg) {
                    appliedGuide = tryGuideIntersect(false, gy, ay);
                }
                if (!appliedGuide && hasX && xFromSeg) {
                    appliedGuide = tryGuideIntersect(true, gx, ax);
                }
                if (!appliedGuide && hasX) {
                    appliedGuide = tryGuideIntersect(true, gx, ax);
                }
                if (!appliedGuide && hasY) {
                    tryGuideIntersect(false, gy, ay);
                }
            }

            result.position = snappedPos;
            result.markerPos = snappedPos;
            sticky.lockedKind = edgeWinner->kind;
            sticky.lockedGeoId = edgeWinner->geoId;
            sticky.lockedPosId = PointPos::none;
            sticky.lockedPos = snappedPos;
            sticky.lockedAlignX = false;
            sticky.lockedAlignY = false;
            return result;
        }
    }

    // -------------------------------------------------------------------------
    // Tier 3: SolidWorks Dynamic Horizontal / Vertical Alignment Guidelines
    // -------------------------------------------------------------------------
    if (allowPoint) {
        bool hasX = false;
        bool hasY = false;
        bool xFromSeg = false;
        bool yFromSeg = false;
        double gx = inputPos.x;
        double gy = inputPos.y;
        Base::Vector2d ax, ay;
        findBestAlignments(inputPos, hasX, gx, ax, xFromSeg, hasY, gy, ay, yFromSeg);

        if (hasX || hasY) {
            result.kind = SnapKind::Alignment;
            result.position = Base::Vector2d(hasX ? gx : inputPos.x, hasY ? gy : inputPos.y);
            result.snappedX = hasX;
            result.snappedY = hasY;

            if (hasX) {
                result.guideSegments.push_back(ax);
                result.guideSegments.push_back(result.position);
            }
            if (hasY) {
                result.guideSegments.push_back(ay);
                result.guideSegments.push_back(result.position);
            }
            if (hasX && hasY) {
                result.markerPos = result.position;
            }

            sticky.lockedKind = SnapKind::Alignment;
            sticky.lockedGeoId = GeoEnum::GeoUndef;
            sticky.lockedPosId = PointPos::none;
            sticky.lockedPos = result.position;
            sticky.lockedAlignX = hasX;
            sticky.alignX = gx;
            sticky.alignAnchorX = ax;
            sticky.alignXFromSegmentStart = xFromSeg;
            sticky.lockedAlignY = hasY;
            sticky.alignY = gy;
            sticky.alignAnchorY = ay;
            sticky.alignYFromSegmentStart = yFromSeg;
            return result;
        }
    }

    sticky.reset();
    return result;
}
