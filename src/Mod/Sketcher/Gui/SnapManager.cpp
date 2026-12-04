// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2023 Pierre-Louis Boyer
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/

#include <algorithm>
#include <cmath>
#include <numbers>

#include <QApplication>

#include <Base/Tools.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "EditModeCoinManager.h"
#include "SnapManager.h"
#include "ViewProviderSketch.h"


using namespace SketcherGui;
using namespace Sketcher;

namespace
{

constexpr int kMaxScanCurves = 250;
constexpr int kMaxScanExternal = 120;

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

EditModeCoinManager::SnapMarkerStyle markerStyleForKind(SnapKind kind)
{
    switch (kind) {
        case SnapKind::Origin:
        case SnapKind::Endpoint:
        case SnapKind::Center:
            return EditModeCoinManager::SnapMarkerStyle::Point;
        case SnapKind::Midpoint:
            return EditModeCoinManager::SnapMarkerStyle::Midpoint;
        case SnapKind::Quadrant:
        case SnapKind::Intersection:
            return EditModeCoinManager::SnapMarkerStyle::Special;
        case SnapKind::Edge:
        case SnapKind::Axis:
            return EditModeCoinManager::SnapMarkerStyle::Edge;
        case SnapKind::Alignment:
        case SnapKind::None:
            return EditModeCoinManager::SnapMarkerStyle::None;
    }
    return EditModeCoinManager::SnapMarkerStyle::None;
}

}  // namespace

/************************************ Attorney *******************************************/

inline int ViewProviderSketchSnapAttorney::getPreselectPoint(const ViewProviderSketch& vp)
{
    return vp.getPreselectPoint();
}

inline int ViewProviderSketchSnapAttorney::getPreselectCross(const ViewProviderSketch& vp)
{
    return vp.getPreselectCross();
}

inline int ViewProviderSketchSnapAttorney::getPreselectCurve(const ViewProviderSketch& vp)
{
    return vp.getPreselectCurve();
}

inline bool ViewProviderSketchSnapAttorney::getActiveSegmentStartPoint(
    const ViewProviderSketch& vp,
    Base::Vector2d& out
)
{
    return vp.getActiveSegmentStartPoint(out);
}

inline std::vector<Sketcher::GeoElementId> ViewProviderSketchSnapAttorney::getDraggedElements(
    const ViewProviderSketch& vp
)
{
    return vp.getDraggedElements();
}

inline void ViewProviderSketchSnapAttorney::drawSnapFeedback(
    ViewProviderSketch& vp,
    const SnapResult& result
)
{
    auto style = markerStyleForKind(result.kind);
    if (result.kind == SnapKind::Alignment && result.snappedX && result.snappedY) {
        style = EditModeCoinManager::SnapMarkerStyle::Special;
    }
    vp.drawSnapFeedback(result.guideSegments, result.markerPos, style);
}

inline void ViewProviderSketchSnapAttorney::clearSnapFeedback(ViewProviderSketch& vp)
{
    vp.clearSnapFeedback();
}

/**************************** ParameterObserver nested class *****************************/
SnapManager::ParameterObserver::ParameterObserver(SnapManager& client)
    : client(client)
{
    initParameters();
    subscribeToParameters();
}

SnapManager::ParameterObserver::~ParameterObserver()
{
    unsubscribeToParameters();
}

void SnapManager::ParameterObserver::initParameters()
{
    // static map to avoid substantial if/else branching
    //
    // key->first               => String of parameter,
    // key->second              => Update function to be called for the parameter,
    str2updatefunction = {
        {"Snap", [this](const std::string& param) { updateSnapParameter(param); }},
        {"SnapToObjects", [this](const std::string& param) { updateSnapToObjectParameter(param); }},
        {"SnapToGrid", [this](const std::string& param) { updateSnapToGridParameter(param); }},
        {"SnapAngle", [this](const std::string& param) { updateSnapAngleParameter(param); }},
    };

    for (auto& val : str2updatefunction) {
        auto string = val.first;
        auto function = val.second;

        function(string);
    }
}

void SnapManager::ParameterObserver::updateSnapParameter(const std::string& parametername)
{
    ParameterGrp::handle hGrp = getParameterGrpHandle();

    client.snapRequested = hGrp->GetBool(parametername.c_str(), true);
}

void SnapManager::ParameterObserver::updateSnapToObjectParameter(const std::string& parametername)
{
    ParameterGrp::handle hGrp = getParameterGrpHandle();

    client.snapToObjectsRequested = hGrp->GetBool(parametername.c_str(), true);
}

void SnapManager::ParameterObserver::updateSnapToGridParameter(const std::string& parametername)
{
    ParameterGrp::handle hGrp = getParameterGrpHandle();

    client.snapToGridRequested = hGrp->GetBool(parametername.c_str(), false);
}

void SnapManager::ParameterObserver::updateSnapAngleParameter(const std::string& parametername)
{
    ParameterGrp::handle hGrp = getParameterGrpHandle();

    client.snapAngle
        = fmod(Base::toRadians(hGrp->GetFloat(parametername.c_str(), 5.)), 2 * std::numbers::pi);
}

void SnapManager::ParameterObserver::subscribeToParameters()
{
    try {
        ParameterGrp::handle hGrp = getParameterGrpHandle();
        hGrp->Attach(this);
    }
    catch (const Base::ValueError& e) {  // ensure that if parameter strings are not well-formed,
                                         // the exception is not propagated
        Base::Console().developerError("SnapManager", "Malformed parameter string: {}\n", e.what());
    }
}

void SnapManager::ParameterObserver::unsubscribeToParameters()
{
    try {
        ParameterGrp::handle hGrp = getParameterGrpHandle();
        hGrp->Detach(this);
    }
    catch (const Base::ValueError& e) {  // ensure that if parameter strings are not well-formed,
                                         // the program is not terminated when calling the noexcept
                                         // destructor.
        Base::Console().developerError("SnapManager", "Malformed parameter string: {}\n", e.what());
    }
}

void SnapManager::ParameterObserver::OnChange(Base::Subject<const char*>& rCaller, const char* sReason)
{
    (void)rCaller;

    auto key = str2updatefunction.find(sReason);
    if (key != str2updatefunction.end()) {
        auto string = key->first;
        auto function = key->second;

        function(string);
    }
}

ParameterGrp::handle SnapManager::ParameterObserver::getParameterGrpHandle()
{
    return App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/Snap"
    );
}

//**************************** SnapManager class ******************************

SnapManager::SnapManager(ViewProviderSketch& vp)
    : viewProvider(vp)
    , angleSnapRequested(false)
    , referencePoint(Base::Vector2d(0., 0.))
    , lastMouseAngle(0.0)
{
    // Create parameter observer and initialise watched parameters
    pObserver = std::make_unique<SnapManager::ParameterObserver>(*this);
}

SnapManager::~SnapManager()
{}

void SnapManager::clearSnapFeedback()
{
    stickyState.reset();
    lastSnapResult = SnapResult {};
    ViewProviderSketchSnapAttorney::clearSnapFeedback(viewProvider);
}

SnapSceneSnapshot SnapManager::buildSceneSnapshot() const
{
    SnapSceneSnapshot snapshot;
    snapshot.scaleFactor = std::max(static_cast<double>(viewProvider.getScaleFactor()), 1e-6);
    snapshot.excludedDragged = ViewProviderSketchSnapAttorney::getDraggedElements(viewProvider);

    Base::Vector2d segStart;
    if (ViewProviderSketchSnapAttorney::getActiveSegmentStartPoint(viewProvider, segStart)) {
        snapshot.activeSegmentStart = segStart;
    }

    Sketcher::SketchObject* obj = viewProvider.getSketchObject();
    if (!obj) {
        return snapshot;
    }

    auto collectGeometry = [&](int geoId, const Part::Geometry* geo) {
        if (!geo) {
            return;
        }
        if (const auto* line = dynamic_cast<const Part::GeomLineSegment*>(geo)) {
            const Base::Vector3d s = line->getStartPoint();
            const Base::Vector3d e = line->getEndPoint();
            snapshot.lines.push_back(SnapLineSegment {
                .geoId = geoId,
                .start = Base::Vector2d(s.x, s.y),
                .end = Base::Vector2d(e.x, e.y),
            });
        }
        else if (const auto* circle = dynamic_cast<const Part::GeomCircle*>(geo)) {
            const Base::Vector3d c = circle->getCenter();
            snapshot.circles.push_back(SnapCircle {
                .geoId = geoId,
                .center = Base::Vector2d(c.x, c.y),
                .radius = circle->getRadius(),
                .isArc = false,
            });
        }
        else if (const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(geo)) {
            const Base::Vector3d c = arc->getCenter();
            const Base::Vector3d s = arc->getStartPoint();
            const Base::Vector3d e = arc->getEndPoint();
            double u = 0.0;
            double v = 0.0;
            arc->getRange(u, v, /*emulateCCW=*/true);
            snapshot.circles.push_back(SnapCircle {
                .geoId = geoId,
                .center = Base::Vector2d(c.x, c.y),
                .radius = arc->getRadius(),
                .isArc = true,
                .startAngle = u,
                .endAngle = v,
                .startPoint = Base::Vector2d(s.x, s.y),
                .endPoint = Base::Vector2d(e.x, e.y),
            });
        }
        else if (const auto* pt = dynamic_cast<const Part::GeomPoint*>(geo)) {
            const Base::Vector3d p = pt->getPoint();
            snapshot.extraPoints.push_back(SnapExtraPoint {
                .geoId = geoId,
                .posId = Sketcher::PointPos::start,
                .pos = Base::Vector2d(p.x, p.y),
                .kind = SnapKind::Endpoint,
            });
        }
        else if (const auto* conic = dynamic_cast<const Part::GeomConic*>(geo)) {
            const Base::Vector3d c = conic->getCenter();
            snapshot.extraPoints.push_back(SnapExtraPoint {
                .geoId = geoId,
                .posId = Sketcher::PointPos::mid,
                .pos = Base::Vector2d(c.x, c.y),
                .kind = SnapKind::Center,
            });
            if (const auto* bounded = dynamic_cast<const Part::GeomArcOfConic*>(geo)) {
                const Base::Vector3d s = bounded->getStartPoint();
                const Base::Vector3d e = bounded->getEndPoint();
                snapshot.extraPoints.push_back(SnapExtraPoint {
                    .geoId = geoId,
                    .posId = Sketcher::PointPos::start,
                    .pos = Base::Vector2d(s.x, s.y),
                    .kind = SnapKind::Endpoint,
                });
                snapshot.extraPoints.push_back(SnapExtraPoint {
                    .geoId = geoId,
                    .posId = Sketcher::PointPos::end,
                    .pos = Base::Vector2d(e.x, e.y),
                    .kind = SnapKind::Endpoint,
                });
            }
        }
        else if (const auto* bsp = dynamic_cast<const Part::GeomBSplineCurve*>(geo)) {
            const Base::Vector3d s = bsp->getStartPoint();
            const Base::Vector3d e = bsp->getEndPoint();
            snapshot.extraPoints.push_back(SnapExtraPoint {
                .geoId = geoId,
                .posId = Sketcher::PointPos::start,
                .pos = Base::Vector2d(s.x, s.y),
                .kind = SnapKind::Endpoint,
            });
            snapshot.extraPoints.push_back(SnapExtraPoint {
                .geoId = geoId,
                .posId = Sketcher::PointPos::end,
                .pos = Base::Vector2d(e.x, e.y),
                .kind = SnapKind::Endpoint,
            });
        }
    };

    const int highestGeo = std::min(obj->getHighestCurveIndex(), kMaxScanCurves - 1);
    for (int geoId = 0; geoId <= highestGeo; ++geoId) {
        collectGeometry(geoId, obj->getGeometry(geoId));
    }

    const int extCount = std::min(obj->getExternalGeometryCount(), kMaxScanExternal);
    for (int extIdx = 0; extIdx < extCount; ++extIdx) {
        const int extGeoId = Sketcher::GeoEnum::RefExt - extIdx;
        collectGeometry(extGeoId, obj->getGeometry(extGeoId));
    }

    return snapshot;
}

SnapResult SnapManager::computeMagneticSnap(
    Base::Vector2d inputPos,
    SnapType mask,
    const SnapSceneSnapshot& snapshot,
    StickySnapState& sticky
)
{
    return MagneticSnapEngine::compute(inputPos, mask, snapshot, sticky);
}

Base::Vector2d SnapManager::snap(Base::Vector2d inputPos, SnapType mask)
{
    if (!snapRequested || QApplication::keyboardModifiers() == Qt::AltModifier) {
        clearSnapFeedback();
        return inputPos;
    }

    Base::Vector2d snapPos = inputPos;

    // 1 - Snap at an angle (Ctrl modifier)
    if ((static_cast<int>(mask) & static_cast<int>(SnapType::Angle)) && angleSnapRequested
        && QApplication::keyboardModifiers() == Qt::ControlModifier
        && snapAtAngle(inputPos, snapPos)) {
        stickyState.reset();
        lastSnapResult = SnapResult {};
        lastSnapResult.position = snapPos;
        ViewProviderSketchSnapAttorney::clearSnapFeedback(viewProvider);
        return snapPos;
    }
    else {
        lastMouseAngle = 0.0;
    }

    // 2 - Direct 2D Magnetic Object & Inference Guideline Snapping (with sticky hysteresis)
    lastSnapResult = SnapResult {};
    lastSnapResult.position = inputPos;

    if ((static_cast<int>(mask)
         & (static_cast<int>(SnapType::Point) | static_cast<int>(SnapType::Edge)))
        && snapToObjectsRequested) {
        const bool fullLock = snapToObject(inputPos, snapPos, mask);
        ViewProviderSketchSnapAttorney::drawSnapFeedback(viewProvider, lastSnapResult);
        if (fullLock) {
            return snapPos;
        }
    }
    else {
        stickyState.reset();
        ViewProviderSketchSnapAttorney::clearSnapFeedback(viewProvider);
    }

    // 3 - Snap remaining unlocked coordinates to grid (never clobbering snapped X or Y!)
    if ((static_cast<int>(mask) & static_cast<int>(SnapType::Grid)) && snapToGridRequested) {
        Base::Vector2d gridSnapResult = snapPos;
        if (snapToGrid(snapPos, gridSnapResult)) {
            if (!lastSnapResult.snappedX) {
                snapPos.x = gridSnapResult.x;
            }
            if (!lastSnapResult.snappedY) {
                snapPos.y = gridSnapResult.y;
            }
            lastSnapResult.position = snapPos;
        }
    }

    return snapPos;
}

bool SnapManager::snapAtAngle(Base::Vector2d inputPos, Base::Vector2d& snapPos)
{
    double length = (inputPos - referencePoint).Length();

    double angle1 = (inputPos - referencePoint).Angle();
    double angle2 = angle1 + (angle1 < 0. ? 2 : -2) * std::numbers::pi;
    lastMouseAngle = abs(angle1 - lastMouseAngle) < abs(angle2 - lastMouseAngle) ? angle1 : angle2;

    double angle = round(lastMouseAngle / snapAngle) * snapAngle;
    snapPos = referencePoint + length * Base::Vector2d(cos(angle), sin(angle));

    return true;
}

bool SnapManager::snapToObject(Base::Vector2d inputPos, Base::Vector2d& snapPos, SnapType mask)
{
    Sketcher::SketchObject* Obj = viewProvider.getSketchObject();
    if (!Obj) {
        return false;
    }

    // First run our direct 2D magnetic snapping engine with sticky hysteresis
    const SnapSceneSnapshot snapshot = buildSceneSnapshot();
    SnapResult magnetic = computeMagneticSnap(inputPos, mask, snapshot, stickyState);

    if (magnetic.hasSnap()) {
        lastSnapResult = magnetic;
        snapPos = magnetic.position;
        return magnetic.snappedX && magnetic.snappedY;
    }

    // Fallback to Coin3D preselection for exotic curve types (e.g. BSplines, hyperbolas, parabolas)
    int VtId = ViewProviderSketchSnapAttorney::getPreselectPoint(viewProvider);
    int CrsId = ViewProviderSketchSnapAttorney::getPreselectCross(viewProvider);
    int CrvId = ViewProviderSketchSnapAttorney::getPreselectCurve(viewProvider);

    if ((static_cast<int>(mask) & static_cast<int>(SnapType::Point)) && (CrsId == 0 || VtId >= 0)) {
        int geoId = GeoEnum::GeoUndef;
        Sketcher::PointPos posId = Sketcher::PointPos::none;
        if (CrsId == 0) {
            geoId = Sketcher::GeoEnum::RtPnt;
            posId = Sketcher::PointPos::start;
        }
        else if (VtId >= 0) {
            Obj->getGeoVertexIndex(VtId, geoId, posId);
        }

        if (!isExcludedPoint(snapshot.excludedDragged, geoId, posId)) {
            const Base::Vector3d pt = Obj->getPoint(geoId, posId);
            snapPos.x = pt.x;
            snapPos.y = pt.y;
            lastSnapResult.kind = (CrsId == 0) ? SnapKind::Origin : SnapKind::Endpoint;
            lastSnapResult.geoId = geoId;
            lastSnapResult.posId = posId;
            lastSnapResult.position = snapPos;
            lastSnapResult.snappedX = true;
            lastSnapResult.snappedY = true;
            lastSnapResult.markerPos = snapPos;
            return true;
        }
    }
    else if ((static_cast<int>(mask) & static_cast<int>(SnapType::Edge))
             && (CrvId >= 0 || CrvId <= Sketcher::GeoEnum::RefExt)
             && !isExcludedCurve(snapshot.excludedDragged, CrvId)) {
        const Part::Geometry* geo = Obj->getGeometry(CrvId);
        auto curve = dynamic_cast<const Part::GeomCurve*>(geo);
        if (curve) {
            Base::Vector3d pointToOverride(inputPos.x, inputPos.y, 0.);
            double pointParam = 0.0;
            try {
                curve->closestParameter(pointToOverride, pointParam);
                pointToOverride = curve->pointAtParameter(pointParam);
            }
            catch (Base::CADKernelError& e) {
                e.reportException();
                return false;
            }
            snapPos.x = pointToOverride.x;
            snapPos.y = pointToOverride.y;
            lastSnapResult.kind = SnapKind::Edge;
            lastSnapResult.geoId = CrvId;
            lastSnapResult.posId = Sketcher::PointPos::none;
            lastSnapResult.position = snapPos;
            lastSnapResult.snappedX = true;
            lastSnapResult.snappedY = true;
            lastSnapResult.markerPos = snapPos;
            return true;
        }
    }

    return false;
}

bool SnapManager::snapToGrid(Base::Vector2d inputPos, Base::Vector2d& snapPos)
{
    // Snap Tolerance in sketch units
    const double snapTol = viewProvider.getGridSize() / 5;

    snapPos = inputPos;

    double tmpX = inputPos.x, tmpY = inputPos.y;

    viewProvider.getClosestGridPoint(tmpX, tmpY);

    bool snapped = false;

    if (inputPos.x < tmpX + snapTol && inputPos.x > tmpX - snapTol) {
        snapPos.x = tmpX;
        snapped = true;
    }

    if (inputPos.y < tmpY + snapTol && inputPos.y > tmpY - snapTol) {
        snapPos.y = tmpY;
        snapped = true;
    }

    return snapped;
}

bool SnapManager::snapToLineMiddle(Base::Vector3d& pointToOverride, const Part::GeomLineSegment* line)
{
    Base::Vector3d startPoint = line->getStartPoint();
    Base::Vector3d endPoint = line->getEndPoint();
    Base::Vector3d midPoint = (startPoint + endPoint) / 2;

    const double lineLen = (endPoint - startPoint).Length();
    if (lineLen <= Precision::Confusion()) {
        return false;
    }

    const double scaleTol = std::max(0.0, static_cast<double>(viewProvider.getScaleFactor()) * MagneticSnapEngine::kSpecialCaptureFactor);
    const double snapRadius = std::clamp(scaleTol, lineLen * 0.04, lineLen * 0.22);
    if ((pointToOverride - midPoint).Length() < snapRadius) {
        pointToOverride = midPoint;
        return true;
    }

    return false;
}

bool SnapManager::snapToArcMiddle(Base::Vector3d& pointToOverride, const Part::GeomArcOfCircle* arc)
{
    if (!arc) {
        return false;
    }
    double u = 0.0;
    double v = 0.0;
    arc->getRange(u, v, true);
    if (v < u) {
        v += 2 * std::numbers::pi;
    }
    const double midAngle = 0.5 * (u + v);
    const Base::Vector3d centerPoint = arc->getCenter();
    const double radius = arc->getRadius();
    const Base::Vector3d midPoint(
        centerPoint.x + radius * std::cos(midAngle),
        centerPoint.y + radius * std::sin(midAngle),
        centerPoint.z
    );

    const double arcLen = radius * (v - u);
    const double scaleTol = std::max(0.0, static_cast<double>(viewProvider.getScaleFactor()) * MagneticSnapEngine::kSpecialCaptureFactor);
    const double snapRadius = std::clamp(scaleTol, arcLen * 0.04, arcLen * 0.22);
    if ((pointToOverride - midPoint).Length() < snapRadius) {
        pointToOverride = midPoint;
        return true;
    }

    return false;
}

bool SnapManager::snapToCircleQuadrant(Base::Vector3d& pointToOverride, const Part::GeomCircle* circle)
{
    if (!circle) {
        return false;
    }
    const double radius = circle->getRadius();
    if (radius <= Precision::Confusion()) {
        return false;
    }

    const Base::Vector3d center = circle->getCenter();
    const double angle = std::atan2(pointToOverride.y - center.y, pointToOverride.x - center.x);
    constexpr double kQuadStep = std::numbers::pi * 0.5;
    constexpr double kQuadTolRad = 8.0 * std::numbers::pi / 180.0;

    const double nearestQuad = std::round(angle / kQuadStep) * kQuadStep;
    if (std::abs(angle - nearestQuad) <= kQuadTolRad) {
        pointToOverride = Base::Vector3d(
            center.x + radius * std::cos(nearestQuad),
            center.y + radius * std::sin(nearestQuad),
            center.z
        );
        return true;
    }
    return false;
}

bool SnapManager::snapToVertexAlignment(Base::Vector2d inputPos, Base::Vector2d& snapPos) const
{
    SnapSceneSnapshot snapshot = buildSceneSnapshot();
    StickySnapState tempSticky;
    SnapResult res = computeMagneticSnap(inputPos, SnapType::Point, snapshot, tempSticky);
    if (res.kind == SnapKind::Alignment) {
        snapPos = res.position;
        return true;
    }
    return false;
}

void SnapManager::setAngleSnapping(bool enable, Base::Vector2d referencepoint)
{
    angleSnapRequested = enable;
    referencePoint = referencepoint;
}

Base::Vector2d SketcherGui::SnapManager::SnapHandle::compute(SnapType mask)
{
    if (!mgr) {
        return cursorPos;
    }
    return mgr->snap(cursorPos, mask);
}
