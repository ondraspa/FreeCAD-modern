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

#include <optional>
#include <string>

#include <Base/Placement.h>
#include <Base/Vector3D.h>
#include <Mod/Part/App/TopoShape.h>

namespace App
{
class DocumentObject;
}

namespace PartDesign
{
class Body;
class Feature;
}  // namespace PartDesign

namespace PartDesignGui
{

enum class Instant3DFeatureKind
{
    Pad,
    Pocket,
    Fillet,
    Chamfer,
};

struct Instant3DTarget
{
    PartDesign::Feature* feature {nullptr};
    PartDesign::Body* body {nullptr};
    Instant3DFeatureKind kind {Instant3DFeatureKind::Pad};
    std::string label;
    std::string propertyName;
    /// Base origin of the linear drag handle in global world coordinates
    Base::Vector3d origin {0.0, 0.0, 0.0};
    /// Unit drag axis direction in global world coordinates
    Base::Vector3d direction {0.0, 0.0, 1.0};
    /// Conversion factor from property value to geometric travel distance along `direction`
    double multFactor {1.0};
    double value {0.0};
    double minValue {0.01};
    double maxValue {1e6};
    bool hasExpression {false};

    /// World position of the drag arrow tip at the current property value
    Base::Vector3d handleTipPosition() const
    {
        return origin + direction * (value * multFactor);
    }
};

struct ShowFinalSnapshot
{
    PartDesign::Body* body {nullptr};
    PartDesign::Feature* tipFeature {nullptr};
    Part::TopoShape finalShape;
    Base::Placement globalPlacement;
};

/**
 * Pure, GUI-independent helper for Instant3D feature target extraction/updates
 * and mid-tree Show Final Tip snapshot resolution.
 */
class Instant3DHelper
{
public:
    /// Resolve a selected object (Pad, Pocket, Fillet, Chamfer, or a Body whose Tip is one)
    /// into an editable Instant3D drag target.
    static std::optional<Instant3DTarget> resolveTarget(App::DocumentObject* selectedObj);

    /// Apply a new dimension value to `target.feature` and recompute the document.
    /// Returns false if the value is invalid or the feature is expression-driven.
    static bool applyValue(const Instant3DTarget& target, double newValue, bool recomputeDoc = true);

    /// Read the current property value back from `target.feature`.
    static std::optional<double> readCurrentValue(const Instant3DTarget& target);

    /// If `editedObj` is a mid-tree feature or sketch inside a PartDesign::Body that has a
    /// distinct downstream Tip shape, return a cached snapshot of that Tip shape for Show Final.
    static std::optional<ShowFinalSnapshot> captureShowFinalSnapshot(App::DocumentObject* editedObj);
};

}  // namespace PartDesignGui
