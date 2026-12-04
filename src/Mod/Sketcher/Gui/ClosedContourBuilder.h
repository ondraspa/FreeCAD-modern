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

#include <array>
#include <cstddef>
#include <vector>

#include <Base/Tools2D.h>

namespace SketcherGui
{

struct ContourSegmentInput
{
    Base::Vector2d start {0.0, 0.0};
    Base::Vector2d end {0.0, 0.0};
};

struct ContourCircleInput
{
    Base::Vector2d center {0.0, 0.0};
    double radius {0.0};
};

struct ContourArcInput
{
    Base::Vector2d center {0.0, 0.0};
    double radius {0.0};
    double startAngle {0.0};
    double endAngle {0.0};
};

struct ContourSceneInput
{
    std::vector<ContourSegmentInput> lines;
    std::vector<ContourCircleInput> circles;
    std::vector<ContourArcInput> arcs;
    std::vector<std::vector<Base::Vector2d>> polylines;
};

struct ClosedContourRegion
{
    /// Ordered CCW boundary vertices of the closed contour region
    std::vector<Base::Vector2d> polygon;
    /// Triangulated mesh indices into `polygon`
    std::vector<std::array<int, 3>> triangles;
    /// Positive area of the closed region
    double area {0.0};
    /// Number of strictly enclosing closed contour regions (0 = outer, >=1 = nested/inner)
    int nestingDepth {0};
};

/**
 * Pure, GUI-independent 2D planar contour detector and triangulator for SolidWorks/Onshape-style
 * Shaded Closed Sketch Contours.
 *
 * Extracts minimal bounded closed faces from non-construction sketch curves (handling single loops,
 * open dangling segments, nested profiles, T-junctions, and crossing multi-contours), computes
 * nesting depth for darker inner shading, and triangulates concave polygons via ear clipping.
 */
class ClosedContourBuilder
{
public:
    static std::vector<ClosedContourRegion> build(const ContourSceneInput& input);

    static bool pointInPolygon(const Base::Vector2d& pt, const std::vector<Base::Vector2d>& poly);
    static std::vector<std::array<int, 3>> triangulatePolygon(
        const std::vector<Base::Vector2d>& ccwPoly
    );
};

}  // namespace SketcherGui
