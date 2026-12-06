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
#include <string>
#include <vector>

#include <Inventor/SbColor.h>
#include <Inventor/SbVec3f.h>

#include <FCGlobal.h>

namespace Gui
{

struct SectionTriangle
{
    SbVec3f a;
    SbVec3f b;
    SbVec3f c;
};

struct SectionMeshGroup
{
    std::string id;
    SbColor capColor {0.72f, 0.80f, 0.90f};
    float hatchAngleDeg {45.0f};
    std::vector<SectionTriangle> triangles;
};

struct SectionSliceResult
{
    SbColor capColor {0.72f, 0.80f, 0.90f};
    std::vector<SbVec3f> capVertices;
    std::vector<int32_t> capIndices;  // -1 terminated triangles for SoIndexedFaceSet
    std::vector<SbVec3f> outlinePoints;
    std::vector<int32_t> outlineVertexCounts;  // per-loop counts for SoLineSet
    std::vector<SbVec3f> hatchSegmentPoints;   // pairs of endpoints (2 pts per segment)
};

/**
 * Pure-geometry tessellation slicer for real-time capped 3D section views.
 * Intersects triangle meshes with an arbitrary plane, stitches closed 2D loops,
 * classifies outer contours vs inner holes, triangulates solid cap polygons,
 * and emits crisp 3D outlines plus clipped diagonal hatch segments.
 */
class GuiExport SectionMeshSlicer
{
public:
    /// Computes an orthonormal basis (outU, outV) perpendicular to unitNormal.
    static void computePlaneBasis(const SbVec3f& unitNormal, SbVec3f& outU, SbVec3f& outV);

    /// Slices a single mesh group against the plane (planeOrigin, planeNormal).
    /// capBias shifts generated cap geometry slightly along -unitNormal to avoid Z-fighting.
    static SectionSliceResult sliceGroup(
        const SectionMeshGroup& group,
        const SbVec3f& planeOrigin,
        const SbVec3f& planeNormal,
        float hatchSpacing = 0.0f,
        float capBias = 0.0f
    );
};

}  // namespace Gui
