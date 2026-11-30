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
#include <map>
#include <tuple>

#include <QBrush>
#include <QColor>
#include <QCursor>
#include <QGraphicsScene>
#include <QGraphicsSceneHoverEvent>
#include <QGraphicsSceneMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QPainterPathStroker>
#include <QPen>

#include <App/Application.h>
#include <App/Document.h>
#include <App/PropertyGeo.h>
#include <Mod/Drawing/App/DraftingTools.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawView.h>
#include <Mod/TechDraw/App/DrawViewBalloon.h>
#include <Mod/TechDraw/Gui/QGSPage.h>
#include <Mod/TechDraw/Gui/Rez.h>
#include <Mod/TechDraw/Gui/ZVALUE.h>

#include "QGMagneticLine.h"

namespace DrawingGui
{

namespace
{

constexpr double kHandleRadiusMm = 2.0;
constexpr double kHitRadiusMm = 3.8;

QPointF viewMmToScene(const TechDraw::DrawView* sourceView, const Base::Vector3d& mmPt)
{
    if (!sourceView) {
        return QPointF(TechDrawGui::Rez::guiX(mmPt.x), TechDrawGui::Rez::guiX(-mmPt.y));
    }
    const double scale = std::max(1e-6, sourceView->getScale());
    const double viewCenterX = TechDrawGui::Rez::guiX(sourceView->X.getValue());
    const double viewCenterY = TechDrawGui::Rez::guiX(-sourceView->Y.getValue());
    return QPointF(
        viewCenterX + TechDrawGui::Rez::guiX(mmPt.x * scale),
        viewCenterY - TechDrawGui::Rez::guiX(mmPt.y * scale)
    );
}

Base::Vector3d sceneToViewMm(const TechDraw::DrawView* sourceView, const QPointF& scenePt)
{
    if (!sourceView) {
        return Base::Vector3d(
            TechDrawGui::Rez::appX(scenePt.x()),
            -TechDrawGui::Rez::appX(scenePt.y()),
            0.0
        );
    }
    const double scale = std::max(1e-6, sourceView->getScale());
    const double viewCenterX = TechDrawGui::Rez::guiX(sourceView->X.getValue());
    const double viewCenterY = TechDrawGui::Rez::guiX(-sourceView->Y.getValue());
    return Base::Vector3d(
        TechDrawGui::Rez::appX(scenePt.x() - viewCenterX) / scale,
        -TechDrawGui::Rez::appX(scenePt.y() - viewCenterY) / scale,
        0.0
    );
}

}  // namespace

QGMagneticLine::QGMagneticLine(
    const std::string& docName,
    const std::string& sourceViewName,
    std::vector<std::string> balloonNames,
    const QPointF& p1Scene,
    const QPointF& p2Scene,
    QGraphicsItem* parent
)
    : QGraphicsObject(parent)
    , m_docName(docName)
    , m_sourceViewName(sourceViewName)
    , m_balloonNames(std::move(balloonNames))
    , m_p1(p1Scene)
    , m_p2(p2Scene)
{
    setAcceptHoverEvents(true);
    setAcceptedMouseButtons(Qt::LeftButton);
    setFlag(QGraphicsItem::ItemIsSelectable, false);
    setZValue(ZVALUE::TRACKER - 1);
    setToolTip(tr("Magnetic Alignment Line — drag endpoints to rotate/resize or drag line to move balloons"));
}

QRectF QGMagneticLine::boundingRect() const
{
    const double pad = TechDrawGui::Rez::guiX(kHitRadiusMm + 1.5);
    const double left = std::min(m_p1.x(), m_p2.x()) - pad;
    const double top = std::min(m_p1.y(), m_p2.y()) - pad;
    const double width = std::abs(m_p2.x() - m_p1.x()) + pad * 2.0;
    const double height = std::abs(m_p2.y() - m_p1.y()) + pad * 2.0;
    return QRectF(left, top, width, height);
}

QPainterPath QGMagneticLine::shape() const
{
    QPainterPath linePath;
    linePath.moveTo(m_p1);
    linePath.lineTo(m_p2);

    QPainterPathStroker stroker;
    stroker.setWidth(TechDrawGui::Rez::guiX(kHitRadiusMm * 2.0));
    QPainterPath hit = stroker.createStroke(linePath);

    const double hr = TechDrawGui::Rez::guiX(kHitRadiusMm);
    hit.addEllipse(m_p1, hr, hr);
    hit.addEllipse(m_p2, hr, hr);
    return hit;
}

void QGMagneticLine::paint(
    QPainter* painter,
    const QStyleOptionGraphicsItem* /*option*/,
    QWidget* /*widget*/
)
{
    if (!painter) {
        return;
    }

    // Do not clutter printed/PDF output — draw only for interactive screen viewports.
    if (painter->device() && painter->device()->devType() == QInternal::Printer) {
        return;
    }

    const bool active = (m_dragPart != DragPart::None || m_hoverPart != DragPart::None);
    const QColor railColor = active ? QColor(37, 99, 235, 220) : QColor(59, 130, 246, 130);

    QPen linePen(railColor, active ? 2.0 : 1.3, Qt::DashLine);
    linePen.setCosmetic(true);
    painter->setPen(linePen);
    painter->setBrush(Qt::NoBrush);
    painter->drawLine(m_p1, m_p2);

    const double hr = TechDrawGui::Rez::guiX(active ? kHandleRadiusMm : (kHandleRadiusMm * 0.72));
    auto drawHandle = [&](const QPointF& pt, bool highlight) {
        QPen hp(highlight ? QColor(29, 78, 216) : railColor, 1.6);
        hp.setCosmetic(true);
        painter->setPen(hp);
        painter->setBrush(highlight ? QColor(37, 99, 235, 210) : QColor(255, 255, 255, 215));
        painter->drawEllipse(pt, hr, hr);
    };

    drawHandle(m_p1, m_dragPart == DragPart::StartHandle || m_hoverPart == DragPart::StartHandle);
    drawHandle(m_p2, m_dragPart == DragPart::EndHandle || m_hoverPart == DragPart::EndHandle);
}

void QGMagneticLine::setEndpointsScene(const QPointF& p1Scene, const QPointF& p2Scene)
{
    prepareGeometryChange();
    m_p1 = p1Scene;
    m_p2 = p2Scene;
    update();
}

QGMagneticLine::DragPart QGMagneticLine::hitTestPart(const QPointF& scenePos) const
{
    const double tol = TechDrawGui::Rez::guiX(kHitRadiusMm);
    if (std::hypot(scenePos.x() - m_p1.x(), scenePos.y() - m_p1.y()) <= tol) {
        return DragPart::StartHandle;
    }
    if (std::hypot(scenePos.x() - m_p2.x(), scenePos.y() - m_p2.y()) <= tol) {
        return DragPart::EndHandle;
    }
    return DragPart::LineBody;
}

void QGMagneticLine::hoverMoveEvent(QGraphicsSceneHoverEvent* event)
{
    if (!event) {
        return;
    }
    m_hoverPart = hitTestPart(event->scenePos());
    setCursor(
        (m_hoverPart == DragPart::StartHandle || m_hoverPart == DragPart::EndHandle)
            ? Qt::SizeAllCursor
            : Qt::OpenHandCursor
    );
    update();
    QGraphicsObject::hoverMoveEvent(event);
}

void QGMagneticLine::hoverLeaveEvent(QGraphicsSceneHoverEvent* event)
{
    m_hoverPart = DragPart::None;
    unsetCursor();
    update();
    QGraphicsObject::hoverLeaveEvent(event);
}

void QGMagneticLine::mousePressEvent(QGraphicsSceneMouseEvent* event)
{
    if (!event || event->button() != Qt::LeftButton) {
        QGraphicsObject::mousePressEvent(event);
        return;
    }
    m_dragPart = hitTestPart(event->scenePos());
    m_dragStartScene = event->scenePos();
    m_dragOrigP1 = m_p1;
    m_dragOrigP2 = m_p2;
    setCursor(Qt::ClosedHandCursor);

    if (App::Document* doc = App::GetApplication().getDocument(m_docName.c_str())) {
        doc->openTransaction("Move Magnetic Line");
        m_inTransaction = true;
    }
    update();
    event->accept();
}

void QGMagneticLine::mouseMoveEvent(QGraphicsSceneMouseEvent* event)
{
    if (!event || m_dragPart == DragPart::None) {
        QGraphicsObject::mouseMoveEvent(event);
        return;
    }

    const QPointF cur = event->scenePos();
    const QPointF delta = cur - m_dragStartScene;
    QPointF nextP1 = m_p1;
    QPointF nextP2 = m_p2;

    if (m_dragPart == DragPart::StartHandle) {
        nextP1 = cur;
        // Hold Shift to constrain line horizontal or vertical
        if (event->modifiers() & Qt::ShiftModifier) {
            if (std::abs(nextP1.x() - m_p2.x()) > std::abs(nextP1.y() - m_p2.y())) {
                nextP1.setY(m_p2.y());
            }
            else {
                nextP1.setX(m_p2.x());
            }
        }
    }
    else if (m_dragPart == DragPart::EndHandle) {
        nextP2 = cur;
        if (event->modifiers() & Qt::ShiftModifier) {
            if (std::abs(nextP2.x() - m_p1.x()) > std::abs(nextP2.y() - m_p1.y())) {
                nextP2.setY(m_p1.y());
            }
            else {
                nextP2.setX(m_p1.x());
            }
        }
    }
    else if (m_dragPart == DragPart::LineBody) {
        nextP1 = m_dragOrigP1 + delta;
        nextP2 = m_dragOrigP2 + delta;
    }

    setEndpointsScene(nextP1, nextP2);
    applyBalloonsToLine();
    event->accept();
}

void QGMagneticLine::mouseReleaseEvent(QGraphicsSceneMouseEvent* event)
{
    if (!event || m_dragPart == DragPart::None) {
        QGraphicsObject::mouseReleaseEvent(event);
        return;
    }
    applyBalloonsToLine();
    m_dragPart = DragPart::None;
    unsetCursor();

    if (m_inTransaction) {
        if (App::Document* doc = App::GetApplication().getDocument(m_docName.c_str())) {
            doc->commitTransaction();
        }
        m_inTransaction = false;
    }
    update();
    event->accept();
}

void QGMagneticLine::applyBalloonsToLine()
{
    App::Document* doc = App::GetApplication().getDocument(m_docName.c_str());
    if (!doc) {
        return;
    }

    TechDraw::DrawView* sourceView = m_sourceViewName.empty()
        ? nullptr
        : dynamic_cast<TechDraw::DrawView*>(doc->getObject(m_sourceViewName.c_str()));

    std::vector<TechDraw::DrawViewBalloon*> balloons;
    balloons.reserve(m_balloonNames.size());
    for (const std::string& name : m_balloonNames) {
        if (auto* b = dynamic_cast<TechDraw::DrawViewBalloon*>(doc->getObject(name.c_str()))) {
            balloons.push_back(b);
        }
    }
    if (balloons.empty()) {
        return;
    }

    const Base::Vector3d startMm = sceneToViewMm(sourceView, m_p1);
    const Base::Vector3d endMm = sceneToViewMm(sourceView, m_p2);
    Drawing::DraftingTools::alignBalloonsOnMagneticLine(balloons, startMm, endMm);
}

void QGMagneticLine::clearFromScene(TechDrawGui::QGSPage* scene)
{
    if (!scene) {
        return;
    }
    std::vector<QGMagneticLine*> existing;
    for (QGraphicsItem* item : scene->items()) {
        if (auto* ml = dynamic_cast<QGMagneticLine*>(item)) {
            existing.push_back(ml);
        }
    }
    for (QGMagneticLine* ml : existing) {
        scene->removeItem(ml);
        delete ml;
    }
}

void QGMagneticLine::syncForPage(TechDrawGui::QGSPage* scene, TechDraw::DrawPage* page)
{
    if (!scene || !page || !page->getDocument()) {
        return;
    }

    clearFromScene(scene);

    App::Document* doc = page->getDocument();
    const std::string docName = doc->getName();

    // Group balloons sharing the same (sourceViewName, rounded start, rounded end)
    using GroupKey = std::tuple<std::string, int, int, int, int>;
    struct LineGroup
    {
        TechDraw::DrawView* sourceView {nullptr};
        Base::Vector3d startMm;
        Base::Vector3d endMm;
        std::vector<std::string> balloonNames;
    };
    std::map<GroupKey, LineGroup> groups;

    for (App::DocumentObject* obj : page->Views.getValues()) {
        auto* balloon = dynamic_cast<TechDraw::DrawViewBalloon*>(obj);
        if (!balloon) {
            continue;
        }
        auto* pStart = dynamic_cast<App::PropertyVector*>(
            balloon->getPropertyByName("MagneticLineStart")
        );
        auto* pEnd = dynamic_cast<App::PropertyVector*>(
            balloon->getPropertyByName("MagneticLineEnd")
        );
        if (!pStart || !pEnd) {
            continue;
        }

        auto* srcView = dynamic_cast<TechDraw::DrawView*>(balloon->SourceView.getValue());
        const std::string srcName = srcView ? srcView->getNameInDocument() : std::string();
        const Base::Vector3d s = pStart->getValue();
        const Base::Vector3d e = pEnd->getValue();

        const GroupKey key(
            srcName,
            static_cast<int>(std::llround(s.x * 2.0)),
            static_cast<int>(std::llround(s.y * 2.0)),
            static_cast<int>(std::llround(e.x * 2.0)),
            static_cast<int>(std::llround(e.y * 2.0))
        );
        auto& grp = groups[key];
        grp.sourceView = srcView;
        grp.startMm = s;
        grp.endMm = e;
        grp.balloonNames.emplace_back(balloon->getNameInDocument());
    }

    for (const auto& [key, grp] : groups) {
        if (grp.balloonNames.size() < 2) {
            continue;
        }
        const QPointF p1 = viewMmToScene(grp.sourceView, grp.startMm);
        const QPointF p2 = viewMmToScene(grp.sourceView, grp.endMm);
        auto* lineItem = new QGMagneticLine(
            docName,
            grp.sourceView ? grp.sourceView->getNameInDocument() : std::string(),
            grp.balloonNames,
            p1,
            p2
        );
        scene->addItem(lineItem);
    }
}

}  // namespace DrawingGui
