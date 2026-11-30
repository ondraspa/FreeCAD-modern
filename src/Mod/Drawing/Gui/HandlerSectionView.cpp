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
#include <set>

#include <gp_Ax2.hxx>
#include <gp_Dir.hxx>

#include <QBrush>
#include <QColor>
#include <QComboBox>
#include <QFormLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPainterPath>
#include <QPen>
#include <QPushButton>
#include <QVBoxLayout>
#include <QWidget>

#include <App/Document.h>
#include <Gui/Control.h>
#include <Gui/MainWindow.h>
#include <Gui/TaskView/TaskDialog.h>
#include <Gui/TaskView/TaskView.h>
#include <Mod/Drawing/App/DraftingTools.h>
#include <Mod/Drawing/App/ProjectionMath.h>
#include <Mod/TechDraw/App/DrawComplexSection.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/App/DrawViewSection.h>
#include <Mod/TechDraw/Gui/QGIView.h>
#include <Mod/TechDraw/Gui/QGSPage.h>
#include <Mod/TechDraw/Gui/QGVPage.h>
#include <Mod/TechDraw/Gui/Rez.h>
#include <Mod/TechDraw/Gui/ZVALUE.h>

#include "HandlerSectionView.h"

namespace DrawingGui
{

class TaskSectionViewOptions: public Gui::TaskView::TaskDialog
{
public:
    explicit TaskSectionViewOptions(HandlerSectionView* handler)
        : m_handler(handler)
    {
        auto* box = new Gui::TaskView::TaskBox(
            QPixmap(),
            QObject::tr("Section View Properties"),
            true,
            nullptr
        );
        auto* body = new QWidget(box);
        auto* form = new QFormLayout(body);
        form->setContentsMargins(6, 6, 6, 6);
        form->setSpacing(6);

        auto* typeCombo = new QComboBox(body);
        typeCombo->addItem(QObject::tr("Simple (Single Plane)"), static_cast<int>(HandlerSectionView::CutType::Simple));
        typeCombo->addItem(QObject::tr("Stepped Offset"), static_cast<int>(HandlerSectionView::CutType::SteppedOffset));
        form->addRow(QObject::tr("Cut type"), typeCombo);

        auto* orientCombo = new QComboBox(body);
        orientCombo->addItem(QObject::tr("Vertical (V)"), static_cast<int>(HandlerSectionView::CutOrientation::Vertical));
        orientCombo->addItem(QObject::tr("Horizontal (H)"), static_cast<int>(HandlerSectionView::CutOrientation::Horizontal));
        orientCombo->addItem(QObject::tr("Aligned 2-Point (A)"), static_cast<int>(HandlerSectionView::CutOrientation::Angular));
        form->addRow(QObject::tr("Orientation"), orientCombo);

        auto* flipBtn = new QPushButton(QObject::tr("Flip Cut Direction (F)"), body);
        form->addRow(flipBtn);

        m_finishStepBtn = new QPushButton(QObject::tr("Finish Stepped Path (Enter)"), body);
        m_finishStepBtn->setVisible(false);
        form->addRow(m_finishStepBtn);

        auto* hint = new QLabel(
            QObject::tr("Snaps to endpoints, centers, midpoints, quadrants & edges • Hold Alt to bypass"),
            body
        );
        hint->setWordWrap(true);
        form->addRow(hint);

        box->groupLayout()->addWidget(body);
        Content.push_back(box);

        QObject::connect(typeCombo, QOverload<int>::of(&QComboBox::currentIndexChanged), body,
                         [this, typeCombo, orientCombo](int idx) {
                             const auto cutType = static_cast<HandlerSectionView::CutType>(
                                 typeCombo->itemData(idx).toInt()
                             );
                             const bool isStepped = (cutType == HandlerSectionView::CutType::SteppedOffset);
                             orientCombo->setEnabled(!isStepped);
                             if (m_finishStepBtn) {
                                 m_finishStepBtn->setVisible(isStepped);
                             }
                             if (m_handler) {
                                 m_handler->setCutType(cutType);
                             }
                         });

        QObject::connect(orientCombo, QOverload<int>::of(&QComboBox::currentIndexChanged), body,
                         [this, orientCombo](int idx) {
                             if (m_handler) {
                                 m_handler->setCutOrientation(
                                     static_cast<HandlerSectionView::CutOrientation>(
                                         orientCombo->itemData(idx).toInt()
                                     )
                                 );
                             }
                         });

        QObject::connect(flipBtn, &QPushButton::clicked, body, [this]() {
            if (m_handler) {
                m_handler->flipDirection();
            }
        });

        QObject::connect(m_finishStepBtn, &QPushButton::clicked, body, [this]() {
            if (m_handler) {
                m_handler->finishSteppedPath();
            }
        });
    }

    void detachHandler() { m_handler = nullptr; }

    QDialogButtonBox::StandardButtons getStandardButtons() const override
    {
        return QDialogButtonBox::Cancel;
    }

    bool reject() override
    {
        if (m_handler) {
            HandlerSectionView* h = m_handler;
            m_handler = nullptr;
            h->quit();
        }
        return true;
    }

private:
    HandlerSectionView* m_handler {nullptr};
    QPushButton* m_finishStepBtn {nullptr};
};

HandlerSectionView::HandlerSectionView(TechDraw::DrawViewPart* baseView)
    : m_baseView(baseView)
{}

HandlerSectionView::~HandlerSectionView()
{
    closePropertyManager();
    clearPreviewItems();
}

void HandlerSectionView::setCutType(CutType type)
{
    m_cutType = type;
    m_steppedPointsScene.clear();
    m_stage = Stage::PickOrigin;
    if (m_steppedPath) {
        m_steppedPath->hide();
    }
    updatePreview(m_lastCursorScene);
}

void HandlerSectionView::setCutOrientation(CutOrientation orient)
{
    m_cutOrientation = orient;
    updatePreview(m_lastCursorScene);
}

void HandlerSectionView::flipDirection()
{
    m_flipDirection = !m_flipDirection;
    updatePreview(m_lastCursorScene);
}

void HandlerSectionView::finishSteppedPath()
{
    if (m_cutType == CutType::SteppedOffset && m_stage == Stage::PickSteppedPoints
        && m_steppedPointsScene.size() >= 2) {
        m_stage = Stage::PlaceSectionView;
        m_snapOverlay.hide();
        if (auto* mw = Gui::getMainWindow()) {
            mw->showMessage(
                QObject::tr("Move cursor to place Stepped Section View • F flips direction • Click to place"),
                4000
            );
        }
        updatePreview(m_lastCursorScene);
    }
}

void HandlerSectionView::openPropertyManager()
{
    if (m_taskDialog || Gui::Control().activeDialog() != nullptr) {
        return;
    }
    TechDraw::DrawPage* page = getPage();
    m_ownerDoc = page ? page->getDocument() : nullptr;
    m_taskDialog = new TaskSectionViewOptions(this);
    Gui::Control().showDialog(m_taskDialog, m_ownerDoc);
}

void HandlerSectionView::closePropertyManager()
{
    if (!m_taskDialog) {
        return;
    }
    m_taskDialog->detachHandler();
    TaskSectionViewOptions* dlg = m_taskDialog;
    m_taskDialog = nullptr;
    if (Gui::Control().activeDialog() == dlg) {
        Gui::Control().closeDialog(m_ownerDoc);
    }
}

void HandlerSectionView::activated()
{
    if (!viewPage || !viewPage->getScene()) {
        quit();
        return;
    }

    createPreviewItems();
    openPropertyManager();
    setWidgetCursor(Qt::CrossCursor);

    if (auto* mw = Gui::getMainWindow()) {
        mw->showMessage(
            QObject::tr("Section View: Click cut anchor on a view (auto-snaps to midpoints/centers/edges) • V/H/A orient • F flip • Esc cancel"),
            6000
        );
    }

    const QPoint localCursor = viewPage->mapFromGlobal(QCursor::pos());
    updatePreview(viewPage->mapToScene(localCursor));
}

void HandlerSectionView::deactivated()
{
    closePropertyManager();
    clearPreviewItems();
    if (viewPage) {
        viewPage->resetCursor();
    }
}

void HandlerSectionView::createPreviewItems()
{
    auto* scene = viewPage ? viewPage->getScene() : nullptr;
    if (!scene) {
        return;
    }

    m_cutLine = new QGraphicsLineItem();
    QPen cutPen(QColor(220, 38, 38), 2.2, Qt::DashDotLine);
    cutPen.setCosmetic(true);
    m_cutLine->setPen(cutPen);
    m_cutLine->setZValue(ZVALUE::TRACKER + 2);
    m_cutLine->hide();
    scene->addItem(m_cutLine);

    m_steppedPath = new QGraphicsPathItem();
    m_steppedPath->setPen(cutPen);
    m_steppedPath->setZValue(ZVALUE::TRACKER + 2);
    m_steppedPath->hide();
    scene->addItem(m_steppedPath);

    m_alignGuide = new QGraphicsLineItem();
    QPen guidePen(QColor(37, 99, 235), 1.4, Qt::DashLine);
    guidePen.setCosmetic(true);
    m_alignGuide->setPen(guidePen);
    m_alignGuide->setZValue(ZVALUE::TRACKER);
    m_alignGuide->hide();
    scene->addItem(m_alignGuide);

    m_ghostRect = new QGraphicsRectItem();
    QPen ghostPen(QColor(37, 99, 235), 2.0, Qt::DashLine);
    ghostPen.setCosmetic(true);
    m_ghostRect->setPen(ghostPen);
    m_ghostRect->setBrush(QBrush(QColor(59, 130, 246, 36)));
    m_ghostRect->setZValue(ZVALUE::TRACKER + 1);
    m_ghostRect->hide();
    scene->addItem(m_ghostRect);

    m_ghostLabel = new QGraphicsSimpleTextItem();
    m_ghostLabel->setBrush(QBrush(QColor(37, 99, 235)));
    m_ghostLabel->setZValue(ZVALUE::TRACKER + 3);
    m_ghostLabel->hide();
    scene->addItem(m_ghostLabel);

    m_snapOverlay.attachToScene(scene);
}

void HandlerSectionView::clearPreviewItems()
{
    m_snapOverlay.clear();
    auto removeSafe = [](QGraphicsItem* item) {
        if (item) {
            if (item->scene()) {
                item->scene()->removeItem(item);
            }
            delete item;
        }
    };
    removeSafe(m_cutLine);
    removeSafe(m_steppedPath);
    removeSafe(m_alignGuide);
    removeSafe(m_ghostRect);
    removeSafe(m_ghostLabel);
    m_cutLine = nullptr;
    m_steppedPath = nullptr;
    m_alignGuide = nullptr;
    m_ghostRect = nullptr;
    m_ghostLabel = nullptr;
}

TechDraw::DrawViewPart* HandlerSectionView::findViewPartAtScenePos(const QPointF& scenePos) const
{
    auto* scene = viewPage ? viewPage->getScene() : nullptr;
    if (!scene) {
        return nullptr;
    }
    for (TechDrawGui::QGIView* qgiv : scene->getViews()) {
        if (!qgiv) {
            continue;
        }
        auto* dvp = dynamic_cast<TechDraw::DrawViewPart*>(qgiv->getViewObject());
        if (!dvp) {
            continue;
        }
        if (qgiv->mapRectToScene(qgiv->boundingRect()).contains(scenePos)) {
            return dvp;
        }
    }
    return nullptr;
}

Base::Vector3d HandlerSectionView::computeCutNormal2D() const
{
    const double flip = m_flipDirection ? -1.0 : 1.0;

    if (m_cutType == CutType::SteppedOffset && m_steppedPointsScene.size() >= 2) {
        const QPointF& p0 = m_steppedPointsScene.front();
        const QPointF& p1 = m_steppedPointsScene.back();
        const double dx = p1.x() - p0.x();
        const double dy = -(p1.y() - p0.y());
        if (std::abs(dy) >= std::abs(dx)) {
            return Base::Vector3d(1.0 * flip, 0.0, 0.0);
        }
        return Base::Vector3d(0.0, 1.0 * flip, 0.0);
    }

    if (m_cutOrientation == CutOrientation::Vertical) {
        return Base::Vector3d(1.0 * flip, 0.0, 0.0);
    }
    if (m_cutOrientation == CutOrientation::Horizontal) {
        return Base::Vector3d(0.0, 1.0 * flip, 0.0);
    }

    const double dx = m_anglePtScene.x() - m_originScene.x();
    const double dy = -(m_anglePtScene.y() - m_originScene.y());
    const double len = std::hypot(dx, dy);
    if (len < 1e-6) {
        return Base::Vector3d(1.0 * flip, 0.0, 0.0);
    }
    return Base::Vector3d((-dy / len) * flip, (dx / len) * flip, 0.0);
}

std::string HandlerSectionView::nextSectionSymbol()
{
    std::set<std::string> used;
    if (TechDraw::DrawPage* page = getPage()) {
        for (App::DocumentObject* obj : page->Views.getValues()) {
            if (auto* sec = dynamic_cast<TechDraw::DrawViewSection*>(obj)) {
                used.insert(sec->SectionSymbol.getValue());
            }
        }
    }
    for (char c = 'A'; c <= 'Z'; ++c) {
        std::string sym(1, c);
        if (!used.contains(sym)) {
            return sym;
        }
    }
    return "AA";
}

void HandlerSectionView::updatePreview(const QPointF& cursorScenePos)
{
    m_lastCursorScene = cursorScenePos;

    if (m_stage == Stage::PickOrigin) {
        TechDraw::DrawViewPart* hovered = m_baseView ? m_baseView : findViewPartAtScenePos(cursorScenePos);
        if (!hovered) {
            if (m_cutLine) {
                m_cutLine->hide();
            }
            m_snapOverlay.hide();
            return;
        }

        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(hovered, cursorScenePos);
        m_snapOverlay.update(snap);

        const QPointF viewCenter(
            TechDrawGui::Rez::guiX(hovered->X.getValue()),
            TechDrawGui::Rez::guiX(-hovered->Y.getValue())
        );
        const double halfSpan = TechDrawGui::Rez::guiX(
            std::max({25.0, hovered->getBoxX() * 0.65, hovered->getBoxY() * 0.65})
        );

        if (m_cutLine && m_cutType == CutType::Simple) {
            if (m_cutOrientation == CutOrientation::Vertical) {
                m_cutLine->setLine(snap.scenePos.x(), viewCenter.y() - halfSpan,
                                   snap.scenePos.x(), viewCenter.y() + halfSpan);
                m_cutLine->show();
            }
            else if (m_cutOrientation == CutOrientation::Horizontal) {
                m_cutLine->setLine(viewCenter.x() - halfSpan, snap.scenePos.y(),
                                   viewCenter.x() + halfSpan, snap.scenePos.y());
                m_cutLine->show();
            }
            else {
                m_cutLine->hide();
            }
        }
        return;
    }

    if (m_stage == Stage::PickAnglePoint) {
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, cursorScenePos);
        m_snapOverlay.update(snap);
        if (m_cutLine) {
            m_cutLine->setLine(m_originScene.x(), m_originScene.y(), snap.scenePos.x(), snap.scenePos.y());
            m_cutLine->show();
        }
        return;
    }

    if (m_stage == Stage::PickSteppedPoints) {
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, cursorScenePos);
        m_snapOverlay.update(snap);
        if (m_steppedPath && !m_steppedPointsScene.empty()) {
            QPainterPath path;
            path.moveTo(m_steppedPointsScene.front());
            for (std::size_t i = 1; i < m_steppedPointsScene.size(); ++i) {
                path.lineTo(m_steppedPointsScene[i]);
            }
            // Orthogonal stepped rubberband from last point to cursor
            const QPointF& prev = m_steppedPointsScene.back();
            if (std::abs(snap.scenePos.x() - prev.x()) >= std::abs(snap.scenePos.y() - prev.y())) {
                path.lineTo(snap.scenePos.x(), prev.y());
            }
            else {
                path.lineTo(prev.x(), snap.scenePos.y());
            }
            m_steppedPath->setPath(path);
            m_steppedPath->show();
        }
        return;
    }

    // Stage::PlaceSectionView
    m_snapOverlay.hide();
    if (!m_baseView) {
        return;
    }

    const Base::Vector3d normal2D = computeCutNormal2D();
    const Base::Vector3d parentPagePos(m_baseView->X.getValue(), m_baseView->Y.getValue(), 0.0);
    const Base::Vector3d cursorPagePos(
        TechDrawGui::Rez::appX(cursorScenePos.x()),
        TechDrawGui::Rez::appX(-cursorScenePos.y()),
        0.0
    );

    Drawing::AlignmentKind alignKind = Drawing::AlignmentKind::Vector;
    if (m_cutType == CutType::SteppedOffset) {
        alignKind = (std::abs(normal2D.x) >= std::abs(normal2D.y))
            ? Drawing::AlignmentKind::Horizontal
            : Drawing::AlignmentKind::Vertical;
    }
    else if (m_cutOrientation == CutOrientation::Vertical) {
        alignKind = Drawing::AlignmentKind::Horizontal;
    }
    else if (m_cutOrientation == CutOrientation::Horizontal) {
        alignKind = Drawing::AlignmentKind::Vertical;
    }

    const Base::Vector3d clampedPagePos = Drawing::ProjectionMath::clampPointToAlignment(
        parentPagePos,
        cursorPagePos,
        alignKind,
        normal2D
    );

    const QPointF parentScene(
        TechDrawGui::Rez::guiX(parentPagePos.x),
        TechDrawGui::Rez::guiX(-parentPagePos.y)
    );
    const QPointF ghostScene(
        TechDrawGui::Rez::guiX(clampedPagePos.x),
        TechDrawGui::Rez::guiX(-clampedPagePos.y)
    );

    const double gw = TechDrawGui::Rez::guiX(std::clamp(m_baseView->getBoxX(), 24.0, 240.0));
    const double gh = TechDrawGui::Rez::guiX(std::clamp(m_baseView->getBoxY(), 24.0, 200.0));

    if (m_alignGuide) {
        m_alignGuide->setLine(parentScene.x(), parentScene.y(), ghostScene.x(), ghostScene.y());
        m_alignGuide->show();
    }
    if (m_ghostRect) {
        m_ghostRect->setRect(ghostScene.x() - gw * 0.5, ghostScene.y() - gh * 0.5, gw, gh);
        m_ghostRect->show();
    }
    if (m_ghostLabel) {
        const std::string sym = nextSectionSymbol();
        const QString prefix = (m_cutType == CutType::SteppedOffset)
            ? QStringLiteral("STEPPED SECTION ")
            : QStringLiteral("SECTION ");
        m_ghostLabel->setText(prefix + QStringLiteral("%1-%1").arg(QString::fromStdString(sym)));
        QFont f = m_ghostLabel->font();
        f.setPointSizeF(30.0);
        m_ghostLabel->setFont(f);
        m_ghostLabel->setPos(ghostScene.x() - gw * 0.5, ghostScene.y() - gh * 0.5 - 50.0);
        m_ghostLabel->show();
    }
}

void HandlerSectionView::mouseMoveEvent(QMouseEvent* event)
{
    if (!viewPage || !event) {
        return;
    }
    updatePreview(viewPage->mapToScene(event->pos()));
    event->accept();
}

void HandlerSectionView::mouseReleaseEvent(QMouseEvent* event)
{
    if (!event) {
        return;
    }
    if (event->button() == Qt::RightButton) {
        if (m_stage == Stage::PickSteppedPoints && m_steppedPointsScene.size() >= 2) {
            finishSteppedPath();
            event->accept();
            return;
        }
        quit();
        event->accept();
        return;
    }
    if (event->button() != Qt::LeftButton || !viewPage) {
        TechDrawHandler::mouseReleaseEvent(event);
        return;
    }

    const QPointF scenePos = viewPage->mapToScene(event->pos());

    if (m_stage == Stage::PickOrigin) {
        if (!m_baseView) {
            m_baseView = findViewPartAtScenePos(scenePos);
        }
        if (!m_baseView) {
            event->accept();
            return;
        }
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, scenePos);
        m_originScene = snap.scenePos;

        if (m_cutType == CutType::SteppedOffset) {
            m_steppedPointsScene.clear();
            m_steppedPointsScene.push_back(m_originScene);
            m_stage = Stage::PickSteppedPoints;
            if (auto* mw = Gui::getMainWindow()) {
                mw->showMessage(
                    QObject::tr("Stepped Section: Click vertices/midpoints for offset steps • Right-click or press Enter when done"),
                    5000
                );
            }
            updatePreview(scenePos);
            event->accept();
            return;
        }

        m_stage = (m_cutOrientation == CutOrientation::Angular) ? Stage::PickAnglePoint
                                                                : Stage::PlaceSectionView;
        if (auto* mw = Gui::getMainWindow()) {
            mw->showMessage(
                m_stage == Stage::PickAnglePoint
                    ? QObject::tr("Click second point for angular cutting line")
                    : QObject::tr("Move cursor to place Section View • Press F to flip direction • Click to place"),
                4000
            );
        }
        updatePreview(scenePos);
        event->accept();
        return;
    }

    if (m_stage == Stage::PickSteppedPoints) {
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, scenePos);
        const QPointF& prev = m_steppedPointsScene.back();
        // Snap next segment orthogonally to create clean stepped offset jogs
        QPointF nextPt = snap.scenePos;
        if (std::abs(nextPt.x() - prev.x()) >= std::abs(nextPt.y() - prev.y())) {
            nextPt.setY(prev.y());
        }
        else {
            nextPt.setX(prev.x());
        }
        if (std::hypot(nextPt.x() - prev.x(), nextPt.y() - prev.y()) >= 3.0) {
            m_steppedPointsScene.push_back(nextPt);
        }
        updatePreview(scenePos);
        event->accept();
        return;
    }

    if (m_stage == Stage::PickAnglePoint) {
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, scenePos);
        m_anglePtScene = snap.scenePos;
        if (std::hypot(m_anglePtScene.x() - m_originScene.x(), m_anglePtScene.y() - m_originScene.y())
            < 5.0) {
            event->accept();
            return;
        }
        m_stage = Stage::PlaceSectionView;
        updatePreview(scenePos);
        event->accept();
        return;
    }

    // Stage::PlaceSectionView — create DrawViewSection or DrawComplexSection cleanly!
    TechDraw::DrawPage* page = getPage();
    if (!page || !page->getDocument() || !m_baseView) {
        quit();
        return;
    }

    const Base::Vector3d normal2D = computeCutNormal2D();
    const Base::Vector3d parentPagePos(m_baseView->X.getValue(), m_baseView->Y.getValue(), 0.0);
    const Base::Vector3d cursorPagePos(
        TechDrawGui::Rez::appX(scenePos.x()),
        TechDrawGui::Rez::appX(-scenePos.y()),
        0.0
    );

    Drawing::AlignmentKind alignKind = Drawing::AlignmentKind::Vector;
    if (m_cutType == CutType::SteppedOffset) {
        alignKind = (std::abs(normal2D.x) >= std::abs(normal2D.y))
            ? Drawing::AlignmentKind::Horizontal
            : Drawing::AlignmentKind::Vertical;
    }
    else if (m_cutOrientation == CutOrientation::Vertical) {
        alignKind = Drawing::AlignmentKind::Horizontal;
    }
    else if (m_cutOrientation == CutOrientation::Horizontal) {
        alignKind = Drawing::AlignmentKind::Vertical;
    }

    const Base::Vector3d placedPagePos = Drawing::ProjectionMath::clampPointToAlignment(
        parentPagePos,
        cursorPagePos,
        alignKind,
        normal2D
    );

    const std::string sym = nextSectionSymbol();
    const double baseScale = std::max(1e-6, m_baseView->getScale());
    App::Document* doc = page->getDocument();

    if (m_cutType == CutType::SteppedOffset && m_steppedPointsScene.size() >= 2) {
        std::vector<Base::Vector3d> ptsViewMm;
        ptsViewMm.reserve(m_steppedPointsScene.size());
        for (const QPointF& sp : m_steppedPointsScene) {
            const double lx = (TechDrawGui::Rez::appX(sp.x()) - m_baseView->X.getValue()) / baseScale;
            const double ly = (TechDrawGui::Rez::appX(-sp.y()) - m_baseView->Y.getValue()) / baseScale;
            ptsViewMm.emplace_back(lx, ly, 0.0);
        }
        doc->openTransaction("Insert Stepped Offset Section");
        Drawing::DraftingTools::createSteppedSectionFrom2DPoints(
            page,
            m_baseView,
            ptsViewMm,
            normal2D,
            sym,
            placedPagePos.x,
            placedPagePos.y
        );
        doc->recompute();
        doc->commitTransaction();

        event->accept();
        quit();
        return;
    }

    // Simple single-plane section view
    const double localX = (TechDrawGui::Rez::appX(m_originScene.x()) - m_baseView->X.getValue()) / baseScale;
    const double localY = (TechDrawGui::Rez::appX(-m_originScene.y()) - m_baseView->Y.getValue()) / baseScale;

    const Base::Vector3d centroid = m_baseView->getOriginalCentroid();
    const gp_Ax2 baseCS = m_baseView->getProjectionCS(centroid);
    const gp_Dir bx = baseCS.XDirection();
    const gp_Dir by = baseCS.YDirection();
    const Base::Vector3d sectionOrigin3D(
        centroid.x + bx.X() * localX + by.X() * localY,
        centroid.y + bx.Y() * localX + by.Y() * localY,
        centroid.z + bx.Z() * localX + by.Z() * localY
    );

    doc->openTransaction("Insert Section View");
    auto* sec = doc->addObject<TechDraw::DrawViewSection>("SectionView");
    if (sec) {
        sec->Label.setValue("Section " + sym + "-" + sym);
        sec->SectionSymbol.setValue(sym);
        sec->BaseView.setValue(m_baseView);
        sec->Source.setValues(m_baseView->Source.getValues());
        sec->XSource.setValues(m_baseView->XSource.getValues());
        sec->ScaleType.setValue(m_baseView->ScaleType.getValue());
        sec->Scale.setValue(m_baseView->Scale.getValue());
        sec->SectionOrigin.setValue(sectionOrigin3D);
        sec->setCSFromBase(normal2D);
        sec->X.setValue(placedPagePos.x);
        sec->Y.setValue(placedPagePos.y);

        Drawing::ProjectionMath::attachViewAlignment(sec, m_baseView, alignKind, normal2D);
        page->addView(sec, false);
    }

    doc->recompute();
    doc->commitTransaction();

    event->accept();
    quit();
}

void HandlerSectionView::keyPressEvent(QKeyEvent* event)
{
    if (!event) {
        return;
    }
    if (event->key() == Qt::Key_Return || event->key() == Qt::Key_Enter) {
        if (m_stage == Stage::PickSteppedPoints && m_steppedPointsScene.size() >= 2) {
            finishSteppedPath();
            event->accept();
            return;
        }
    }
    else if (event->key() == Qt::Key_V) {
        m_cutOrientation = CutOrientation::Vertical;
        updatePreview(m_lastCursorScene);
        event->accept();
    }
    else if (event->key() == Qt::Key_H) {
        m_cutOrientation = CutOrientation::Horizontal;
        updatePreview(m_lastCursorScene);
        event->accept();
    }
    else if (event->key() == Qt::Key_A) {
        m_cutOrientation = CutOrientation::Angular;
        updatePreview(m_lastCursorScene);
        event->accept();
    }
    else if (event->key() == Qt::Key_F) {
        flipDirection();
        event->accept();
    }
    else if (event->key() == Qt::Key_Escape) {
        quit();
        event->accept();
    }
}

}  // namespace DrawingGui
