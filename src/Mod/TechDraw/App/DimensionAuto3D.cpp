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
#include <limits>
#include <numbers>
#include <string>
#include <unordered_set>
#include <vector>

#include <BRepAdaptor_Curve.hxx>
#include <BRep_Tool.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_BezierCurve.hxx>
#include <HLRAlgo_Projector.hxx>
#include <Precision.hxx>
#include <TopExp.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_Vertex.hxx>
#include <gp_Ax2.hxx>
#include <gp_Circ.hxx>
#include <gp_Pnt.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Trsf.hxx>

#include <App/DocumentObject.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/GroupExtension.h>
#include <App/Link.h>
#include <Base/Tools.h>
#include <Base/Vector3D.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/App/TopoShape.h>

#include "DimensionAuto3D.h"
#include "DrawBrokenView.h"
#include "DrawUtil.h"
#include "DrawViewDetail.h"
#include "DrawViewPart.h"
#include "Geometry.h"
#include "ShapeExtractor.h"
#include "ShapeUtils.h"

namespace TechDraw
{

namespace
{

struct SourceCandidate
{
    App::DocumentObject* rootObj {nullptr};
    std::string subPrefix;
    TopoDS_Shape shape;
};

struct ViewProjector
{
    Base::Vector3d centroid;
    double scale {1.0};
    gp_Ax2 viewAxis;
    gp_Trsf rotTrsf;
    bool hasRot {false};
    HLRAlgo_Projector projector;
    Base::Vector3d viewDir;

    explicit ViewProjector(const DrawViewPart* dvp)
        : centroid(dvp->getOriginalCentroid())
        , scale(dvp->getScale())
        , viewAxis(dvp->getProjectionCS(Base::Vector3d(0.0, 0.0, 0.0)))
        , projector(
              dvp->Perspective.getValue()
                  ? HLRAlgo_Projector(
                        viewAxis,
                        std::max(static_cast<double>(Precision::Confusion()), dvp->Focus.getValue())
                    )
                  : HLRAlgo_Projector(viewAxis)
          )
        , viewDir(viewAxis.Direction().X(), viewAxis.Direction().Y(), viewAxis.Direction().Z())
    {
        if (!DrawUtil::fpCompare(dvp->Rotation.getValue(), 0.0)) {
            hasRot = true;
            rotTrsf.SetRotation(viewAxis.Axis(), Base::toRadians(dvp->Rotation.getValue()));
        }
    }

    Base::Vector2d project(const Base::Vector3d& p3d) const
    {
        gp_Pnt gp(
            (p3d.x - centroid.x) * scale,
            (p3d.y - centroid.y) * scale,
            (p3d.z - centroid.z) * scale
        );
        if (hasRot) {
            gp.Transform(rotTrsf);
        }
        gp_Pnt2d prj;
        projector.Project(gp, prj);
        return Base::Vector2d(prj.X(), -prj.Y());
    }

    Base::Vector2d project(const gp_Pnt& p) const
    {
        return project(Base::Vector3d(p.X(), p.Y(), p.Z()));
    }

    double depth(const Base::Vector3d& p3d) const
    {
        return (p3d - centroid).Dot(viewDir);
    }

    double depth(const gp_Pnt& p) const
    {
        return depth(Base::Vector3d(p.X(), p.Y(), p.Z()));
    }
};

void collectCandidatesRecursive(
    App::DocumentObject* rootObj,
    App::DocumentObject* curObj,
    const std::string& prefix,
    std::vector<SourceCandidate>& out,
    std::unordered_set<const App::DocumentObject*>& visited
)
{
    if (!curObj || !visited.insert(curObj).second) {
        return;
    }

    if (curObj->isDerivedFrom<App::Link>()) {
        TopoDS_Shape shape;
        try {
            shape = Part::Feature::getShape(
                rootObj,
                Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform,
                prefix.empty() ? nullptr : prefix.c_str()
            );
        }
        catch (...) {
            shape.Nullify();
        }
        if (!ShapeUtils::isShapeReallyNull(shape)) {
            out.push_back({rootObj, prefix, shape});
        }
        return;
    }

    if (curObj->isDerivedFrom<Part::Feature>()) {
        TopoDS_Shape shape;
        try {
            if (prefix.empty() && rootObj == curObj) {
                shape = ShapeExtractor::getLocatedShape(curObj);
            }
            else {
                shape = Part::Feature::getShape(
                    rootObj,
                    Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform,
                    prefix.c_str()
                );
            }
        }
        catch (...) {
            shape.Nullify();
        }
        if (!ShapeUtils::isShapeReallyNull(shape)) {
            out.push_back({rootObj, prefix, shape});
        }
        return;
    }

    if (auto* gex = curObj->getExtensionByType<App::GroupExtension>(true)) {
        const bool isGeoGroup
            = curObj->hasExtension(App::GeoFeatureGroupExtension::getExtensionClassTypeId());
        for (App::DocumentObject* child : gex->Group.getValues()) {
            if (!child) {
                continue;
            }
            if (isGeoGroup) {
                const std::string nextPrefix = prefix + child->getNameInDocument() + ".";
                collectCandidatesRecursive(rootObj, child, nextPrefix, out, visited);
            }
            else {
                // Plain App::DocumentObjectGroup has no placement of its own; children are top-level roots.
                collectCandidatesRecursive(child, child, std::string(), out, visited);
            }
        }
    }
}

std::vector<SourceCandidate> collect3dSources(const DrawViewPart* dvp)
{
    std::vector<SourceCandidate> candidates;
    std::unordered_set<const App::DocumentObject*> visited;
    for (App::DocumentObject* src : dvp->getAllSources()) {
        if (!src) {
            continue;
        }
        collectCandidatesRecursive(src, src, std::string(), candidates, visited);
    }
    return candidates;
}

bool isLinear3dEdge(const TopoDS_Edge& edge)
{
    BRepAdaptor_Curve adapt(edge);
    if (adapt.GetType() == GeomAbs_Line) {
        return true;
    }
    if (adapt.GetType() == GeomAbs_BezierCurve) {
        Handle(Geom_BezierCurve) curve = adapt.Bezier();
        return !curve.IsNull() && curve->Degree() == 1;
    }
    if (adapt.GetType() == GeomAbs_BSplineCurve) {
        Handle(Geom_BSplineCurve) curve = adapt.BSpline();
        return !curve.IsNull() && curve->Degree() == 1;
    }
    return false;
}

double wrapAngleToRange(double angle, double startAngle)
{
    constexpr double twoPi = 2.0 * std::numbers::pi;
    while (angle < startAngle - 1e-6) {
        angle += twoPi;
    }
    while (angle > startAngle + twoPi + 1e-6) {
        angle -= twoPi;
    }
    return angle;
}

bool verifySubShapeExists(App::DocumentObject* obj, const std::string& subName, TopAbs_ShapeEnum expectedType)
{
    if (!obj || subName.empty()) {
        return false;
    }
    try {
        TopoDS_Shape s = Part::Feature::getShape(
            obj,
            Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                | Part::ShapeOption::Transform,
            subName.c_str()
        );
        return !s.IsNull() && s.ShapeType() == expectedType;
    }
    catch (...) {
        return false;
    }
}

bool matchVertex2dTo3d(
    const DrawViewPart* dvp,
    const ViewProjector& proj,
    const std::vector<SourceCandidate>& candidates,
    int vertIdx,
    double tol,
    ReferenceEntry& outRef
)
{
    TechDraw::VertexPtr v2d = dvp->getProjVertexByIndex(vertIdx);
    if (!v2d || v2d->getCosmetic() || v2d->isReference()) {
        return false;
    }

    const Base::Vector2d target(v2d->x(), v2d->y());
    constexpr double kTieEps = 1e-4;

    bool found = false;
    double bestDist = std::numeric_limits<double>::max();
    double bestDepth = -std::numeric_limits<double>::max();
    App::DocumentObject* bestObj = nullptr;
    std::string bestSub;

    for (const auto& cand : candidates) {
        TopTools_IndexedMapOfShape vMap;
        TopExp::MapShapes(cand.shape, TopAbs_VERTEX, vMap);
        for (int k = 1; k <= vMap.Extent(); ++k) {
            const gp_Pnt p3d = BRep_Tool::Pnt(TopoDS::Vertex(vMap(k)));
            const Base::Vector2d p2d = proj.project(p3d);
            const double dist = (p2d - target).Length();
            if (dist > tol) {
                continue;
            }
            const double d = proj.depth(p3d);
            const bool better = !found
                || (dist + kTieEps < bestDist)
                || (std::abs(dist - bestDist) <= kTieEps && d > bestDepth);
            if (better) {
                found = true;
                bestDist = dist;
                bestDepth = d;
                bestObj = cand.rootObj;
                bestSub = cand.subPrefix + "Vertex" + std::to_string(k);
            }
        }
    }

    if (!found || !verifySubShapeExists(bestObj, bestSub, TopAbs_VERTEX)) {
        return false;
    }

    outRef = ReferenceEntry(bestObj, bestSub);
    return true;
}

bool matchStraightEdge2dTo3d(
    const ViewProjector& proj,
    const std::vector<SourceCandidate>& candidates,
    const Base::Vector2d& p0,
    const Base::Vector2d& p1,
    double tol,
    ReferenceEntry& outRef
)
{
    constexpr double kTieEps = 1e-4;

    bool found = false;
    double bestErr = std::numeric_limits<double>::max();
    double bestDepth = -std::numeric_limits<double>::max();
    App::DocumentObject* bestObj = nullptr;
    std::string bestSub;

    for (const auto& cand : candidates) {
        TopTools_IndexedMapOfShape eMap;
        TopExp::MapShapes(cand.shape, TopAbs_EDGE, eMap);
        for (int k = 1; k <= eMap.Extent(); ++k) {
            const TopoDS_Edge& edge = TopoDS::Edge(eMap(k));
            if (BRep_Tool::Degenerated(edge) || !isLinear3dEdge(edge)) {
                continue;
            }
            BRepAdaptor_Curve adapt(edge);
            const gp_Pnt g0 = adapt.Value(adapt.FirstParameter());
            const gp_Pnt g1 = adapt.Value(adapt.LastParameter());
            const Base::Vector2d q0 = proj.project(g0);
            const Base::Vector2d q1 = proj.project(g1);

            const double errFwd = std::max((q0 - p0).Length(), (q1 - p1).Length());
            const double errRev = std::max((q0 - p1).Length(), (q1 - p0).Length());
            const double err = std::min(errFwd, errRev);
            if (err > tol) {
                continue;
            }

            const double d = 0.5 * (proj.depth(g0) + proj.depth(g1));
            const bool better = !found
                || (err + kTieEps < bestErr)
                || (std::abs(err - bestErr) <= kTieEps && d > bestDepth);
            if (better) {
                found = true;
                bestErr = err;
                bestDepth = d;
                bestObj = cand.rootObj;
                bestSub = cand.subPrefix + "Edge" + std::to_string(k);
            }
        }
    }

    if (!found || !verifySubShapeExists(bestObj, bestSub, TopAbs_EDGE)) {
        return false;
    }

    outRef = ReferenceEntry(bestObj, bestSub);
    return true;
}

bool matchCurvedEdge2dTo3d(
    const ViewProjector& proj,
    const std::vector<SourceCandidate>& candidates,
    const TechDraw::BaseGeomPtr& geom2d,
    double tol,
    ReferenceEntry& outRef
)
{
    const TopoDS_Edge occ2d = geom2d->getOCCEdge();
    if (occ2d.IsNull()) {
        return false;
    }

    BRepAdaptor_Curve c2d(occ2d);
    const double u0 = c2d.FirstParameter();
    const double u1 = c2d.LastParameter();
    if (!std::isfinite(u0) || !std::isfinite(u1) || std::abs(u1 - u0) < 1e-12) {
        return false;
    }

    constexpr int kSamples = 9;
    std::array<Base::Vector2d, kSamples> pts2d;
    for (int i = 0; i < kSamples; ++i) {
        const double t = static_cast<double>(i) / static_cast<double>(kSamples - 1);
        const gp_Pnt p = c2d.Value(u0 + t * (u1 - u0));
        pts2d[static_cast<size_t>(i)] = Base::Vector2d(p.X(), p.Y());
    }

    bool hasKnown2dCenter = false;
    Base::Vector2d known2dCenter;
    const GeomType gType = geom2d->getGeomType();
    if (gType == GeomType::CIRCLE || gType == GeomType::ARCOFCIRCLE) {
        auto circ = std::static_pointer_cast<TechDraw::Circle>(geom2d);
        known2dCenter = Base::Vector2d(circ->center.x, circ->center.y);
        hasKnown2dCenter = true;
    }
    else if (gType == GeomType::ELLIPSE || gType == GeomType::ARCOFELLIPSE) {
        auto ell = std::static_pointer_cast<TechDraw::Ellipse>(geom2d);
        known2dCenter = Base::Vector2d(ell->center.x, ell->center.y);
        hasKnown2dCenter = true;
    }

    constexpr double kTieEps = 1e-4;
    bool found = false;
    double bestErr = std::numeric_limits<double>::max();
    double bestDepth = -std::numeric_limits<double>::max();
    App::DocumentObject* bestObj = nullptr;
    std::string bestSub;

    for (const auto& cand : candidates) {
        TopTools_IndexedMapOfShape eMap;
        TopExp::MapShapes(cand.shape, TopAbs_EDGE, eMap);
        for (int k = 1; k <= eMap.Extent(); ++k) {
            const TopoDS_Edge& edge3d = TopoDS::Edge(eMap(k));
            if (BRep_Tool::Degenerated(edge3d)) {
                continue;
            }
            BRepAdaptor_Curve c3d(edge3d);
            if (c3d.GetType() == GeomAbs_Line) {
                continue;
            }

            double err = std::numeric_limits<double>::max();
            double depthVal = 0.0;

            if (c3d.GetType() == GeomAbs_Circle) {
                const gp_Circ circ = c3d.Circle();
                const double r3d = circ.Radius();
                if (r3d < Precision::Confusion()) {
                    continue;
                }
                const gp_Pnt center3d = circ.Location();
                const Base::Vector2d c2 = proj.project(center3d);
                if (hasKnown2dCenter && (c2 - known2dCenter).Length() > tol * 2.0) {
                    continue;
                }

                const gp_Dir xDir = circ.XAxis().Direction();
                const gp_Dir yDir = circ.YAxis().Direction();
                const gp_Pnt pX(
                    center3d.X() + xDir.X() * r3d,
                    center3d.Y() + xDir.Y() * r3d,
                    center3d.Z() + xDir.Z() * r3d
                );
                const gp_Pnt pY(
                    center3d.X() + yDir.X() * r3d,
                    center3d.Y() + yDir.Y() * r3d,
                    center3d.Z() + yDir.Z() * r3d
                );

                const Base::Vector2d uVec = proj.project(pX) - c2;
                const Base::Vector2d vVec = proj.project(pY) - c2;
                const double det = uVec.x * vVec.y - uVec.y * vVec.x;
                if (std::abs(det) < 1e-9) {
                    // Circle is viewed nearly edge-on (projects to a line segment)
                    continue;
                }

                const bool isClosed3d = BRep_Tool::IsClosed(edge3d)
                    || std::abs((c3d.LastParameter() - c3d.FirstParameter()) - 2.0 * std::numbers::pi)
                        < 1e-4;
                const double pStart = std::min(c3d.FirstParameter(), c3d.LastParameter());
                const double pEnd = std::max(c3d.FirstParameter(), c3d.LastParameter());
                const double angTol = std::max(1e-3, tol / std::max(1e-3, r3d * proj.scale));

                double maxRadialErr = 0.0;
                bool ok = true;
                for (const auto& q : pts2d) {
                    const Base::Vector2d dVec = q - c2;
                    const double a = (dVec.x * vVec.y - dVec.y * vVec.x) / det;
                    const double b = (uVec.x * dVec.y - uVec.y * dVec.x) / det;
                    const double radialErr = std::abs(std::hypot(a, b) - 1.0) * r3d * proj.scale;
                    if (radialErr > tol) {
                        ok = false;
                        break;
                    }
                    if (!isClosed3d) {
                        const double theta = wrapAngleToRange(std::atan2(b, a), pStart);
                        if (theta < pStart - angTol || theta > pEnd + angTol) {
                            ok = false;
                            break;
                        }
                    }
                    maxRadialErr = std::max(maxRadialErr, radialErr);
                }

                if (!ok) {
                    continue;
                }
                err = maxRadialErr;
                depthVal = proj.depth(center3d);
            }
            else {
                // General 3D curve (ellipse / BSpline / Bezier) — compare sampled projections.
                const double t0 = c3d.FirstParameter();
                const double t1 = c3d.LastParameter();
                if (!std::isfinite(t0) || !std::isfinite(t1) || std::abs(t1 - t0) < 1e-12) {
                    continue;
                }
                std::array<Base::Vector2d, kSamples> proj3d;
                double dSum = 0.0;
                for (int i = 0; i < kSamples; ++i) {
                    const double frac = static_cast<double>(i) / static_cast<double>(kSamples - 1);
                    const gp_Pnt gp = c3d.Value(t0 + frac * (t1 - t0));
                    proj3d[static_cast<size_t>(i)] = proj.project(gp);
                    dSum += proj.depth(gp);
                }
                double errFwd = 0.0;
                double errRev = 0.0;
                for (int i = 0; i < kSamples; ++i) {
                    errFwd = std::max(
                        errFwd,
                        (proj3d[static_cast<size_t>(i)] - pts2d[static_cast<size_t>(i)]).Length()
                    );
                    errRev = std::max(
                        errRev,
                        (proj3d[static_cast<size_t>(kSamples - 1 - i)]
                         - pts2d[static_cast<size_t>(i)])
                            .Length()
                    );
                }
                err = std::min(errFwd, errRev);
                if (err > tol) {
                    continue;
                }
                depthVal = dSum / static_cast<double>(kSamples);
            }

            const bool better = !found
                || (err + kTieEps < bestErr)
                || (std::abs(err - bestErr) <= kTieEps && depthVal > bestDepth);
            if (better) {
                found = true;
                bestErr = err;
                bestDepth = depthVal;
                bestObj = cand.rootObj;
                bestSub = cand.subPrefix + "Edge" + std::to_string(k);
            }
        }
    }

    if (!found || !verifySubShapeExists(bestObj, bestSub, TopAbs_EDGE)) {
        return false;
    }

    outRef = ReferenceEntry(bestObj, bestSub);
    return true;
}

bool matchEdge2dTo3d(
    const DrawViewPart* dvp,
    const ViewProjector& proj,
    const std::vector<SourceCandidate>& candidates,
    int edgeIdx,
    double tol,
    ReferenceEntry& outRef
)
{
    TechDraw::BaseGeomPtr geom = dvp->getGeomByIndex(edgeIdx);
    if (!geom || geom->getCosmetic() || geom->source() != SourceType::GEOMETRY) {
        return false;
    }

    // Do not try to resolve silhouette outlines or UV iso curves to arbitrary 3D BRep edges.
    const EdgeClass eClass = geom->getClassOfEdge();
    if (eClass == EdgeClass::OUTLINE || eClass == EdgeClass::UVISO) {
        return false;
    }

    if (geom->getGeomType() == GeomType::GENERIC) {
        auto gen = std::static_pointer_cast<TechDraw::Generic>(geom);
        if (gen->points.size() < 2) {
            return false;
        }
        const Base::Vector2d p0(gen->points.front().x, gen->points.front().y);
        const Base::Vector2d p1(gen->points.back().x, gen->points.back().y);
        return matchStraightEdge2dTo3d(proj, candidates, p0, p1, tol, outRef);
    }

    return matchCurvedEdge2dTo3d(proj, candidates, geom, tol, outRef);
}

}  // namespace

bool DimensionAuto3D::isAxonometricOrObliqueView(const DrawViewPart* dvp)
{
    if (!dvp) {
        return false;
    }
    if (dvp->isDerivedFrom<DrawBrokenView>()) {
        return false;
    }

    Base::Vector3d dir = dvp->Direction.getValue();
    const double len = dir.Length();
    if (len < 1e-9) {
        return false;
    }
    dir /= len;

    const double maxAxisComponent
        = std::max({std::abs(dir.x), std::abs(dir.y), std::abs(dir.z)});
    // Principal orthographic views (±X, ±Y, ±Z) have maxAxisComponent == 1.0.
    // Isometric has 1/sqrt(3) ≈ 0.577; dimetric/trimetric/oblique views are below 0.999.
    return maxAxisComponent < 0.999;
}

ReferenceVector DimensionAuto3D::resolve3dReferencesFrom2d(
    const DrawViewPart* dvp,
    const ReferenceVector& refs2d
)
{
    if (!dvp || !dvp->hasGeometry() || refs2d.empty()) {
        return {};
    }
    if (dvp->isDerivedFrom<DrawBrokenView>() || dvp->isDerivedFrom<DrawViewDetail>()) {
        return {};
    }

    const auto candidates = collect3dSources(dvp);
    if (candidates.empty()) {
        return {};
    }

    const ViewProjector proj(dvp);
    const double tol = std::max(1e-3, 1e-2 * std::min(1.0, std::max(0.01, proj.scale)));

    ReferenceVector resolved;
    resolved.reserve(refs2d.size());

    for (const auto& ref : refs2d) {
        if (ref.getObject() != dvp || ref.getSubName().empty()) {
            return {};
        }

        const std::string subName = ref.getSubName();
        const std::string gType = DrawUtil::getGeomTypeFromName(subName);
        const int idx = DrawUtil::getIndexFromName(subName);
        if (idx < 0) {
            return {};
        }

        ReferenceEntry matched;
        bool ok = false;
        if (gType == "Vertex") {
            ok = matchVertex2dTo3d(dvp, proj, candidates, idx, tol, matched);
        }
        else if (gType == "Edge") {
            ok = matchEdge2dTo3d(dvp, proj, candidates, idx, tol, matched);
        }

        if (!ok) {
            return {};
        }
        resolved.push_back(matched);
    }

    return resolved;
}

bool DimensionAuto3D::is3dCircularReference(const ReferenceEntry& ref3d)
{
    if (!ref3d.is3d() || !ref3d.getObject() || ref3d.getSubName(true).empty()) {
        return false;
    }
    try {
        TopoDS_Shape s = Part::Feature::getShape(
            ref3d.getObject(),
            Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                | Part::ShapeOption::Transform,
            ref3d.getSubName(true).c_str()
        );
        if (s.IsNull() || s.ShapeType() != TopAbs_EDGE) {
            return false;
        }
        BRepAdaptor_Curve adapt(TopoDS::Edge(s));
        return adapt.GetType() == GeomAbs_Circle;
    }
    catch (...) {
        return false;
    }
}

}  // namespace TechDraw
