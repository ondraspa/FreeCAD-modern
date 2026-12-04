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

#pragma once

#include <cstdint>
#include <optional>
#include <vector>

#include <Base/Tools2D.h>
#include <Mod/Sketcher/App/GeoEnum.h>
#include <Mod/Sketcher/App/GeoList.h>

namespace SketcherGui
{

enum class SnapType
{
    None = 0x0,
    Angle = 0x1,
    Point = 0x2,
    Edge = 0x4,
    Grid = 0x8,

    All = Angle | Point | Edge | Grid
};

enum class SnapKind : std::uint8_t
{
    None,
    Origin,
    Endpoint,
    Center,
    Midpoint,
    Quadrant,
    Intersection,
    Edge,
    Axis,
    Alignment
};

struct SnapResult
{
    SnapKind kind = SnapKind::None;
    int geoId = Sketcher::GeoEnum::GeoUndef;
    Sketcher::PointPos posId = Sketcher::PointPos::none;
    Base::Vector2d position {0.0, 0.0};
    bool snappedX = false;
    bool snappedY = false;
    /// Pairs of 2D endpoints (anchor, snappedPos) drawn as dashed SolidWorks inference guides
    std::vector<Base::Vector2d> guideSegments;
    /// Glowing target marker drawn on the locked snap target in the 3D sketch view
    std::optional<Base::Vector2d> markerPos;

    bool hasSnap() const
    {
        return kind != SnapKind::None;
    }

    bool hasGeometricTarget() const
    {
        return kind != SnapKind::None && kind != SnapKind::Alignment
            && kind != SnapKind::Intersection;
    }
};

struct SnapLineSegment
{
    int geoId = Sketcher::GeoEnum::GeoUndef;
    Base::Vector2d start {0.0, 0.0};
    Base::Vector2d end {0.0, 0.0};
};

struct SnapCircle
{
    int geoId = Sketcher::GeoEnum::GeoUndef;
    Base::Vector2d center {0.0, 0.0};
    double radius = 0.0;
    bool isArc = false;
    double startAngle = 0.0;
    double endAngle = 0.0;
    Base::Vector2d startPoint {0.0, 0.0};
    Base::Vector2d endPoint {0.0, 0.0};
};

struct SnapExtraPoint
{
    int geoId = Sketcher::GeoEnum::GeoUndef;
    Sketcher::PointPos posId = Sketcher::PointPos::start;
    Base::Vector2d pos {0.0, 0.0};
    SnapKind kind = SnapKind::Endpoint;
};

struct SnapSceneSnapshot
{
    double scaleFactor = 1.0;
    std::vector<SnapLineSegment> lines;
    std::vector<SnapCircle> circles;
    std::vector<SnapExtraPoint> extraPoints;
    std::vector<Sketcher::GeoElementId> excludedDragged;
    std::optional<Base::Vector2d> activeSegmentStart;
};

struct StickySnapState
{
    SnapKind lockedKind = SnapKind::None;
    int lockedGeoId = Sketcher::GeoEnum::GeoUndef;
    Sketcher::PointPos lockedPosId = Sketcher::PointPos::none;
    Base::Vector2d lockedPos {0.0, 0.0};

    bool lockedAlignX = false;
    double alignX = 0.0;
    Base::Vector2d alignAnchorX {0.0, 0.0};
    bool alignXFromSegmentStart = false;

    bool lockedAlignY = false;
    double alignY = 0.0;
    Base::Vector2d alignAnchorY {0.0, 0.0};
    bool alignYFromSegmentStart = false;

    void reset()
    {
        lockedKind = SnapKind::None;
        lockedGeoId = Sketcher::GeoEnum::GeoUndef;
        lockedPosId = Sketcher::PointPos::none;
        lockedPos = Base::Vector2d(0.0, 0.0);
        lockedAlignX = false;
        alignX = 0.0;
        alignAnchorX = Base::Vector2d(0.0, 0.0);
        alignXFromSegmentStart = false;
        lockedAlignY = false;
        alignY = 0.0;
        alignAnchorY = Base::Vector2d(0.0, 0.0);
        alignYFromSegmentStart = false;
    }
};

/// Pure, GUI-independent 2D magnetic snapping engine with SolidWorks-style sticky hysteresis,
/// off-line midpoint/quadrant/intersection capture, curve+guide intersections, and H/V guidelines.
class MagneticSnapEngine
{
public:
    static constexpr double kPointCaptureFactor = 0.28;
    static constexpr double kPointReleaseFactor = 0.44;
    static constexpr double kSpecialCaptureFactor = 0.26;
    static constexpr double kSpecialReleaseFactor = 0.40;
    static constexpr double kEdgeCaptureFactor = 0.22;
    static constexpr double kEdgeReleaseFactor = 0.34;
    static constexpr double kAlignCaptureFactor = 0.20;
    static constexpr double kAlignReleaseFactor = 0.33;

    static SnapResult compute(
        Base::Vector2d inputPos,
        SnapType mask,
        const SnapSceneSnapshot& snapshot,
        StickySnapState& sticky
    );
};

}  // namespace SketcherGui
