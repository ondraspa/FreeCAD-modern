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
#include <cstring>

#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ObjectIdentifier.h>
#include <Base/Exception.h>
#include <Mod/Part/App/GizmoHelper.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureChamfer.h>
#include <Mod/PartDesign/App/FeatureExtrude.h>
#include <Mod/PartDesign/App/FeatureFillet.h>
#include <Mod/PartDesign/App/FeaturePad.h>
#include <Mod/PartDesign/App/FeaturePocket.h>

#include "Instant3DHelper.h"

namespace PartDesignGui
{

namespace
{

Base::Placement getGlobalBodyPlacement(PartDesign::Body* body, App::DocumentObject* feature)
{
    if (body) {
        return App::GeoFeature::getGlobalPlacement(body);
    }
    if (feature) {
        return App::GeoFeature::getGlobalPlacement(feature);
    }
    return {};
}

bool propertyHasExpression(App::DocumentObject* obj, const char* propName)
{
    if (!obj || !propName) {
        return false;
    }
    try {
        const auto path = App::ObjectIdentifier::parse(obj, propName);
        return obj->getExpression(path).expression != nullptr;
    }
    catch (...) {
        return false;
    }
}

std::optional<Instant3DTarget> extractExtrudeTarget(
    PartDesign::FeatureExtrude* extrude,
    PartDesign::Body* body
)
{
    if (!extrude || extrude->isError()) {
        return std::nullopt;
    }

    const char* typeStr = extrude->Type.getValueAsString();
    if (!typeStr || std::strcmp(typeStr, "Length") != 0) {
        return std::nullopt;
    }

    try {
        Part::TopoShape profileShape = extrude->getProfileShape();
        if (profileShape.isNull()) {
            return std::nullopt;
        }

        Base::Vector3d localOrigin = getMidPointFromProfile(profileShape);
        Base::Vector3d rawDir = extrude->Direction.getValue();
        if (rawDir.Length() <= 1e-9) {
            rawDir = extrude->getProfileNormal();
        }
        if (rawDir.Length() <= 1e-9) {
            return std::nullopt;
        }

        const double dirSign = extrude->Reversed.getValue() ? -1.0 : 1.0;
        Base::Vector3d localDir = rawDir.Normalized() * dirSign;

        try {
            const double effectiveStartOffset = extrude->getStartOffset();
            localOrigin += localDir * effectiveStartOffset;
        }
        catch (const Base::Exception&) {
            // Optional start offset may throw if reference is missing; keep profile origin.
        }

        const Base::Vector3d sketchNormal = extrude->getProfileNormal().Normalized();
        const double lengthFactor = std::abs(rawDir.Normalized().Dot(sketchNormal));
        const char* sideType = extrude->SideType.getValueAsString();
        double multFactor = (sideType && std::strcmp(sideType, "Symmetric") == 0) ? 0.5 : 1.0;
        if (extrude->AlongSketchNormal.getValue() && lengthFactor > 1e-6) {
            multFactor /= lengthFactor;
        }

        const Base::Placement globalPlm = getGlobalBodyPlacement(body, extrude);
        Base::Vector3d worldOrigin;
        globalPlm.multVec(localOrigin, worldOrigin);
        Base::Vector3d worldDir;
        globalPlm.getRotation().multVec(localDir, worldDir);
        if (worldDir.Length() <= 1e-9) {
            return std::nullopt;
        }
        worldDir.Normalize();

        Instant3DTarget target;
        target.feature = extrude;
        target.body = body;
        target.kind = extrude->isDerivedFrom<PartDesign::Pocket>()
            ? Instant3DFeatureKind::Pocket
            : Instant3DFeatureKind::Pad;
        target.label = (target.kind == Instant3DFeatureKind::Pocket) ? "Pocket Depth" : "Pad Length";
        target.propertyName = "Length";
        target.origin = worldOrigin;
        target.direction = worldDir;
        target.multFactor = multFactor;
        target.value = extrude->Length.getValue();
        target.minValue = 0.01;
        target.maxValue = 1e6;
        target.hasExpression = propertyHasExpression(extrude, "Length");
        return target;
    }
    catch (...) {
        return std::nullopt;
    }
}

std::optional<Instant3DTarget> extractFilletTarget(PartDesign::Fillet* fillet, PartDesign::Body* body)
{
    if (!fillet || fillet->isError()) {
        return std::nullopt;
    }

    try {
        Part::TopoShape baseShape = fillet->getBaseTopoShape(true);
        if (baseShape.isNull()) {
            return std::nullopt;
        }
        std::vector<Part::TopoShape> edges = fillet->getContinuousEdges(baseShape);
        if (edges.empty()) {
            return std::nullopt;
        }

        Part::TopoShape edge = edges[0];
        auto [face1, face2] = getAdjacentFacesFromEdge(edge, baseShape);
        if (face1.IsNull() || face2.IsNull()) {
            return std::nullopt;
        }

        DraggerPlacementProps props1 = getDraggerPlacementFromEdgeAndFace(edge, face1);
        DraggerPlacementProps props2 = getDraggerPlacementFromEdgeAndFace(edge, face2);
        if (props1.dir.Length() <= 1e-9) {
            return std::nullopt;
        }

        double correction = 1.0;
        if (props2.dir.Length() > 1e-9) {
            const double angle = props1.dir.GetAngle(props2.dir);
            const double halfTan = std::tan(angle / 2.0);
            if (std::isfinite(halfTan) && std::abs(halfTan) > 1e-4) {
                correction = 1.0 / halfTan;
            }
        }

        const Base::Placement globalPlm = getGlobalBodyPlacement(body, fillet);
        Base::Vector3d worldOrigin;
        globalPlm.multVec(props1.position, worldOrigin);
        Base::Vector3d worldDir;
        globalPlm.getRotation().multVec(props1.dir.Normalized(), worldDir);
        if (worldDir.Length() <= 1e-9) {
            return std::nullopt;
        }
        worldDir.Normalize();

        Instant3DTarget target;
        target.feature = fillet;
        target.body = body;
        target.kind = Instant3DFeatureKind::Fillet;
        target.label = "Fillet R";
        target.propertyName = "Radius";
        target.origin = worldOrigin;
        target.direction = worldDir;
        target.multFactor = correction;
        target.value = fillet->Radius.getValue();
        target.minValue = 0.01;
        target.maxValue = 1e6;
        target.hasExpression = propertyHasExpression(fillet, "Radius");
        return target;
    }
    catch (...) {
        return std::nullopt;
    }
}

std::optional<Instant3DTarget> extractChamferTarget(
    PartDesign::Chamfer* chamfer,
    PartDesign::Body* body
)
{
    if (!chamfer || chamfer->isError()) {
        return std::nullopt;
    }

    try {
        Part::TopoShape baseShape = chamfer->getBaseTopoShape(true);
        if (baseShape.isNull()) {
            return std::nullopt;
        }
        std::vector<Part::TopoShape> edges = chamfer->getContinuousEdges(baseShape);
        if (edges.empty()) {
            return std::nullopt;
        }

        Part::TopoShape edge = edges[0];
        auto [face1, face2] = getAdjacentFacesFromEdge(edge, baseShape);
        if (face1.IsNull() || face2.IsNull()) {
            return std::nullopt;
        }

        DraggerPlacementProps props1 = getDraggerPlacementFromEdgeAndFace(edge, face1);
        DraggerPlacementProps props2 = getDraggerPlacementFromEdgeAndFace(edge, face2);
        if (chamfer->FlipDirection.getValue()) {
            std::swap(props1, props2);
        }
        if (props1.dir.Length() <= 1e-9) {
            return std::nullopt;
        }

        const Base::Placement globalPlm = getGlobalBodyPlacement(body, chamfer);
        Base::Vector3d worldOrigin;
        globalPlm.multVec(props1.position, worldOrigin);
        Base::Vector3d worldDir;
        globalPlm.getRotation().multVec(props1.dir.Normalized(), worldDir);
        if (worldDir.Length() <= 1e-9) {
            return std::nullopt;
        }
        worldDir.Normalize();

        Instant3DTarget target;
        target.feature = chamfer;
        target.body = body;
        target.kind = Instant3DFeatureKind::Chamfer;
        target.label = "Chamfer";
        target.propertyName = "Size";
        target.origin = worldOrigin;
        target.direction = worldDir;
        target.multFactor = 1.0;
        target.value = chamfer->Size.getValue();
        target.minValue = 0.01;
        target.maxValue = 1e6;
        target.hasExpression = propertyHasExpression(chamfer, "Size");
        return target;
    }
    catch (...) {
        return std::nullopt;
    }
}

}  // namespace

std::optional<Instant3DTarget> Instant3DHelper::resolveTarget(App::DocumentObject* selectedObj)
{
    if (!selectedObj) {
        return std::nullopt;
    }

    App::DocumentObject* candidate = selectedObj;
    PartDesign::Body* body = nullptr;

    if (auto* selBody = dynamic_cast<PartDesign::Body*>(selectedObj)) {
        body = selBody;
        candidate = selBody->Tip.getValue();
    }
    else {
        body = PartDesign::Body::findBodyOf(selectedObj);
    }

    if (!candidate) {
        return std::nullopt;
    }

    if (auto* extrude = dynamic_cast<PartDesign::FeatureExtrude*>(candidate)) {
        if (extrude->isDerivedFrom<PartDesign::Pad>()
            || extrude->isDerivedFrom<PartDesign::Pocket>()) {
            return extractExtrudeTarget(extrude, body);
        }
    }
    if (auto* fillet = dynamic_cast<PartDesign::Fillet*>(candidate)) {
        return extractFilletTarget(fillet, body);
    }
    if (auto* chamfer = dynamic_cast<PartDesign::Chamfer*>(candidate)) {
        return extractChamferTarget(chamfer, body);
    }

    return std::nullopt;
}

bool Instant3DHelper::applyValue(const Instant3DTarget& target, double newValue, bool recomputeDoc)
{
    if (!target.feature || !std::isfinite(newValue) || target.hasExpression) {
        return false;
    }

    const double clamped = std::clamp(newValue, target.minValue, target.maxValue);
    switch (target.kind) {
        case Instant3DFeatureKind::Pad:
        case Instant3DFeatureKind::Pocket: {
            auto* extrude = dynamic_cast<PartDesign::FeatureExtrude*>(target.feature);
            if (!extrude) {
                return false;
            }
            extrude->Length.setValue(clamped);
            break;
        }
        case Instant3DFeatureKind::Fillet: {
            auto* fillet = dynamic_cast<PartDesign::Fillet*>(target.feature);
            if (!fillet) {
                return false;
            }
            fillet->Radius.setValue(clamped);
            break;
        }
        case Instant3DFeatureKind::Chamfer: {
            auto* chamfer = dynamic_cast<PartDesign::Chamfer*>(target.feature);
            if (!chamfer) {
                return false;
            }
            chamfer->Size.setValue(clamped);
            break;
        }
    }

    if (recomputeDoc && target.feature->getDocument()) {
        target.feature->getDocument()->recompute();
    }
    return true;
}

std::optional<double> Instant3DHelper::readCurrentValue(const Instant3DTarget& target)
{
    if (!target.feature) {
        return std::nullopt;
    }
    switch (target.kind) {
        case Instant3DFeatureKind::Pad:
        case Instant3DFeatureKind::Pocket:
            if (auto* extrude = dynamic_cast<PartDesign::FeatureExtrude*>(target.feature)) {
                return extrude->Length.getValue();
            }
            break;
        case Instant3DFeatureKind::Fillet:
            if (auto* fillet = dynamic_cast<PartDesign::Fillet*>(target.feature)) {
                return fillet->Radius.getValue();
            }
            break;
        case Instant3DFeatureKind::Chamfer:
            if (auto* chamfer = dynamic_cast<PartDesign::Chamfer*>(target.feature)) {
                return chamfer->Size.getValue();
            }
            break;
    }
    return std::nullopt;
}

std::optional<ShowFinalSnapshot> Instant3DHelper::captureShowFinalSnapshot(
    App::DocumentObject* editedObj
)
{
    if (!editedObj) {
        return std::nullopt;
    }

    PartDesign::Body* body = PartDesign::Body::findBodyOf(editedObj);
    if (!body) {
        return std::nullopt;
    }

    auto* tipFeature = dynamic_cast<PartDesign::Feature*>(body->Tip.getValue());
    if (!tipFeature || tipFeature == editedObj) {
        return std::nullopt;
    }

    Part::TopoShape tipShape = tipFeature->Shape.getShape();
    if (tipShape.isNull()) {
        tipShape = body->Shape.getShape();
    }
    if (tipShape.isNull()) {
        return std::nullopt;
    }

    ShowFinalSnapshot snap;
    snap.body = body;
    snap.tipFeature = tipFeature;
    snap.finalShape = tipShape;
    snap.globalPlacement = App::GeoFeature::getGlobalPlacement(body);
    return snap;
}

}  // namespace PartDesignGui
