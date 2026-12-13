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

#include <Mod/TechDraw/TechDrawGlobal.h>

#include "DimensionReferences.h"

namespace TechDraw
{

class DrawViewPart;

/**
 * Automatic 2D-to-3D reference resolver for TechDraw dimensions.
 *
 * Maps 2D projected subelements (EdgeN, VertexN) on a DrawViewPart back to their
 * corresponding 3D source geometry subelements using the view's exact HLR projection
 * transform (centroid, scale, rotation, projection CS). Used to measure true 3D
 * dimensions automatically on isometric/axonometric/oblique views and when toggling
 * MeasureType to "True".
 */
class TechDrawExport DimensionAuto3D
{
public:
    /**
     * Returns true when dvp's viewing direction is not aligned with any principal
     * world axis (±X, ±Y, ±Z) — e.g. isometric, dimetric, trimetric, or oblique views
     * where axis-aligned model geometry is foreshortened on paper.
     */
    static bool isAxonometricOrObliqueView(const DrawViewPart* dvp);

    /**
     * Resolves every 2D reference in refs2d (DrawViewPart + EdgeN/VertexN) to its
     * matching 3D source reference (sourceObject + subName).
     *
     * Returns an empty vector if any reference cannot be matched cleanly to 3D source
     * geometry (e.g. cosmetic geometry, silhouette outlines, or broken views).
     */
    static ReferenceVector resolve3dReferencesFrom2d(
        const DrawViewPart* dvp,
        const ReferenceVector& refs2d
    );

    /**
     * Returns true if ref3d resolves to an analytic 3D circle or circular arc edge.
     */
    static bool is3dCircularReference(const ReferenceEntry& ref3d);
};

}  // namespace TechDraw
