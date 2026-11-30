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

#include <QBrush>
#include <QColor>
#include <QDoubleSpinBox>
#include <QFormLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPen>
#include <QWidget>

#include <App/Document.h>
#include <Gui/Control.h>
#include <Gui/MainWindow.h>
#include <Gui/TaskView/TaskDialog.h>
#include <Gui/TaskView/TaskView.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawViewDetail.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/Gui/QGIView.h>
#include <Mod/TechDraw/Gui/QGSPage.h>
#include <Mod/TechDraw/Gui/QGVPage.h>
#include <Mod/TechDraw/Gui/Rez.h>
#include <Mod/TechDraw/Gui/ZVALUE.h>

#include "HandlerDetailView.h"

namespace DrawingGui
{

class TaskDetailViewOptions: public Gui::TaskView::TaskDialog
{
public:
    TaskDetailViewOptions(
        HandlerDetailView* handler,
        double initialScaleFactor,
        const std::string& initialRef
    )
        : m_handler(handler)
    {
        auto* box = new Gui::TaskView::TaskBox(
            QPixmap(),
            QObject::tr("Detail View Properties"),
            true,
            nullptr
        );
        auto* body = new QWidget(box);
        auto* form = new QFormLayout(body);
        form->setContentsMargins(6, 6, 6, 6);
        form->setSpacing(6);

        auto* refEdit = new QLineEdit(QString::fromStdString(initialRef), body);
        refEdit->setMaxLength(4);
        form->addRow(QObject::tr("Label"), refEdit);

        auto* scaleSpin = new QDoubleSpinBox(body);
        scaleSpin->setRange(1.1, 20.0);
        scaleSpin->setDecimals(2);
        scaleSpin->setSingleStep(0.5);
        scaleSpin->setSuffix(QStringLiteral("x"));
        scaleSpin->setValue(initialScaleFactor);
        form->addRow(QObject::tr("Magnification"), scaleSpin);

        auto* hint = new QLabel(
            QObject::tr("Click center (snaps to hole centers/vertices/midpoints), click radius, then click to place"),
            body
        );
        hint->setWordWrap(true);
        form->addRow(hint);

        box->groupLayout()->addWidget(body);
        Content.push_back(box);

        QObject::connect(scaleSpin, QOverload<double>::of(&QDoubleSpinBox::valueChanged), body,
                         [this](double val) {
                             if (m_handler) {
                                 m_handler->setScaleFactor(val);
                             }
                         });

        QObject::connect(refEdit, &QLineEdit::textChanged, body, [this](const QString& text) {
            if (m_handler) {
                m_handler->setCustomReference(text.trimmed().toStdString());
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
            HandlerDetailView* h = m_handler;
            m_handler = nullptr;
            h->quit();
        }
        return true;
    }

private:
    HandlerDetailView* m_handler {nullptr};
};

HandlerDetailView::HandlerDetailView(TechDraw::DrawViewPart* baseView)
    : m_baseView(baseView)
{}

HandlerDetailView::~HandlerDetailView()
{
    closePropertyManager();
    clearPreviewItems();
}

void HandlerDetailView::setScaleFactor(double factor)
{
    m_scaleFactor = std::clamp(factor, 1.1, 20.0);
    updatePreview(m_lastCursorScene);
}

void HandlerDetailView::setCustomReference(const std::string& ref)
{
    m_customReference = ref;
    updatePreview(m_lastCursorScene);
}

void HandlerDetailView::openPropertyManager()
{
    if (m_taskDialog || Gui::Control().activeDialog() != nullptr) {
        return;
    }
    TechDraw::DrawPage* page = getPage();
    m_ownerDoc = page ? page->getDocument() : nullptr;
    m_taskDialog = new TaskDetailViewOptions(this, m_scaleFactor, nextDetailReference());
    Gui::Control().showDialog(m_taskDialog, m_ownerDoc);
}

void HandlerDetailView::closePropertyManager()
{
    if (!m_taskDialog) {
        return;
    }
    m_taskDialog->detachHandler();
    TaskDetailViewOptions* dlg = m_taskDialog;
    m_taskDialog = nullptr;
    if (Gui::Control().activeDialog() == dlg) {
        Gui::Control().closeDialog(m_ownerDoc);
    }
}

void HandlerDetailView::activated()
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
            QObject::tr("Detail View: Click center on a view (auto-snaps), click radius, then click to place • Esc to cancel"),
            6000
        );
    }
}

void HandlerDetailView::deactivated()
{
    closePropertyManager();
    clearPreviewItems();
    if (viewPage) {
        viewPage->resetCursor();
    }
}

void HandlerDetailView::createPreviewItems()
{
    auto* scene = viewPage ? viewPage->getScene() : nullptr;
    if (!scene) {
        return;
    }

    m_detailCircle = new QGraphicsEllipseItem();
    QPen pen(QColor(220, 38, 38), 2.0, Qt::DashLine);
    pen.setCosmetic(true);
    m_detailCircle->setPen(pen);
    m_detailCircle->setBrush(QBrush(QColor(220, 38, 38, 22)));
    m_detailCircle->setZValue(ZVALUE::TRACKER + 2);
    m_detailCircle->hide();
    scene->addItem(m_detailCircle);

    m_ghostCircle = new QGraphicsEllipseItem();
    QPen ghostPen(QColor(37, 99, 235), 2.0, Qt::DashLine);
    ghostPen.setCosmetic(true);
    m_ghostCircle->setPen(ghostPen);
    m_ghostCircle->setBrush(QBrush(QColor(59, 130, 246, 36)));
    m_ghostCircle->setZValue(ZVALUE::TRACKER);
    m_ghostCircle->hide();
    scene->addItem(m_ghostCircle);

    m_ghostLabel = new QGraphicsSimpleTextItem();
    m_ghostLabel->setBrush(QBrush(QColor(37, 99, 235)));
    m_ghostLabel->setZValue(ZVALUE::TRACKER + 3);
    m_ghostLabel->hide();
    scene->addItem(m_ghostLabel);

    m_snapOverlay.attachToScene(scene);
}

void HandlerDetailView::clearPreviewItems()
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
    removeSafe(m_detailCircle);
    removeSafe(m_ghostCircle);
    removeSafe(m_ghostLabel);
    m_detailCircle = nullptr;
    m_ghostCircle = nullptr;
    m_ghostLabel = nullptr;
}

TechDraw::DrawViewPart* HandlerDetailView::findViewPartAtScenePos(const QPointF& scenePos) const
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

std::string HandlerDetailView::nextDetailReference()
{
    if (!m_customReference.empty()) {
        return m_customReference;
    }
    std::set<std::string> used;
    if (TechDraw::DrawPage* page = getPage()) {
        for (App::DocumentObject* obj : page->Views.getValues()) {
            if (auto* det = dynamic_cast<TechDraw::DrawViewDetail*>(obj)) {
                used.insert(det->Reference.getValue());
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

void HandlerDetailView::updatePreview(const QPointF& cursorScenePos)
{
    m_lastCursorScene = cursorScenePos;

    if (m_stage == Stage::PickCenter) {
        TechDraw::DrawViewPart* hovered = m_baseView ? m_baseView : findViewPartAtScenePos(cursorScenePos);
        if (hovered) {
            const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(hovered, cursorScenePos);
            m_snapOverlay.update(snap);
        }
        else {
            m_snapOverlay.hide();
        }
        return;
    }

    if (m_stage == Stage::PickRadius) {
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, cursorScenePos);
        m_snapOverlay.update(snap);
        m_radiusScene = std::max(
            TechDrawGui::Rez::guiX(2.0),
            std::hypot(snap.scenePos.x() - m_centerScene.x(), snap.scenePos.y() - m_centerScene.y())
        );
        if (m_detailCircle) {
            m_detailCircle->setRect(
                m_centerScene.x() - m_radiusScene,
                m_centerScene.y() - m_radiusScene,
                m_radiusScene * 2.0,
                m_radiusScene * 2.0
            );
            m_detailCircle->show();
        }
        return;
    }

    if (m_stage == Stage::PlaceDetail) {
        const double ghostR = m_radiusScene * m_scaleFactor;
        const SnapResult snap = DrawingSnapHelper::snapToSheetAndViews(
            getPage(),
            viewPage ? viewPage->getScene() : nullptr,
            cursorScenePos,
            ghostR,
            ghostR
        );
        m_snapOverlay.update(snap);
        const QPointF placed = snap.scenePos;

        if (m_ghostCircle) {
            m_ghostCircle->setRect(
                placed.x() - ghostR,
                placed.y() - ghostR,
                ghostR * 2.0,
                ghostR * 2.0
            );
            m_ghostCircle->show();
        }
        if (m_ghostLabel) {
            const std::string ref = nextDetailReference();
            m_ghostLabel->setText(
                QStringLiteral("DETAIL %1 (%2x)").arg(QString::fromStdString(ref)).arg(m_scaleFactor, 0, 'g', 3)
            );
            QFont f = m_ghostLabel->font();
            f.setPointSizeF(30.0);
            m_ghostLabel->setFont(f);
            m_ghostLabel->setPos(placed.x() - ghostR, placed.y() - ghostR - 50.0);
            m_ghostLabel->show();
        }
    }
}

void HandlerDetailView::mouseMoveEvent(QMouseEvent* event)
{
    if (!viewPage || !event) {
        return;
    }
    updatePreview(viewPage->mapToScene(event->pos()));
    event->accept();
}

void HandlerDetailView::mouseReleaseEvent(QMouseEvent* event)
{
    if (!event) {
        return;
    }
    if (event->button() == Qt::RightButton) {
        quit();
        event->accept();
        return;
    }
    if (event->button() != Qt::LeftButton || !viewPage) {
        TechDrawHandler::mouseReleaseEvent(event);
        return;
    }

    const QPointF scenePos = viewPage->mapToScene(event->pos());

    if (m_stage == Stage::PickCenter) {
        if (!m_baseView) {
            m_baseView = findViewPartAtScenePos(scenePos);
        }
        if (!m_baseView) {
            event->accept();
            return;
        }
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, scenePos);
        m_centerScene = snap.scenePos;
        m_stage = Stage::PickRadius;
        if (auto* mw = Gui::getMainWindow()) {
            mw->showMessage(QObject::tr("Move outward to set detail radius and click"), 4000);
        }
        updatePreview(scenePos);
        event->accept();
        return;
    }

    if (m_stage == Stage::PickRadius) {
        const SnapResult snap = DrawingSnapHelper::snapToViewGeometry(m_baseView, scenePos);
        m_radiusScene = std::max(
            TechDrawGui::Rez::guiX(2.0),
            std::hypot(snap.scenePos.x() - m_centerScene.x(), snap.scenePos.y() - m_centerScene.y())
        );
        m_stage = Stage::PlaceDetail;
        if (auto* mw = Gui::getMainWindow()) {
            mw->showMessage(QObject::tr("Click where to place the magnified Detail View"), 4000);
        }
        updatePreview(scenePos);
        event->accept();
        return;
    }

    // Stage::PlaceDetail — create TechDraw::DrawViewDetail!
    TechDraw::DrawPage* page = getPage();
    if (!page || !page->getDocument() || !m_baseView) {
        quit();
        return;
    }

    const double ghostR = m_radiusScene * m_scaleFactor;
    const SnapResult snap = DrawingSnapHelper::snapToSheetAndViews(
        page,
        viewPage ? viewPage->getScene() : nullptr,
        scenePos,
        ghostR,
        ghostR
    );

    const double baseScale = std::max(1e-6, m_baseView->getScale());
    const QPointF basePosScene(
        TechDrawGui::Rez::guiX(m_baseView->X.getValue()),
        TechDrawGui::Rez::guiX(-m_baseView->Y.getValue())
    );
    const QPointF displaceScene = m_centerScene - basePosScene;
    const Base::Vector3d anchorUnscaled(
        TechDrawGui::Rez::appX(displaceScene.x() / baseScale),
        TechDrawGui::Rez::appX(-displaceScene.y() / baseScale),
        0.0
    );
    const double radiusUnscaled = TechDrawGui::Rez::appX(m_radiusScene / baseScale);
    const std::string ref = nextDetailReference();

    App::Document* doc = page->getDocument();
    doc->openTransaction("Insert Detail View");

    auto* detail = doc->addObject<TechDraw::DrawViewDetail>("DetailView");
    if (detail) {
        detail->Label.setValue("Detail " + ref);
        detail->Reference.setValue(ref);
        detail->BaseView.setValue(m_baseView);
        detail->Source.setValues(m_baseView->Source.getValues());
        detail->XSource.setValues(m_baseView->XSource.getValues());
        detail->Direction.setValue(m_baseView->Direction.getValue());
        detail->XDirection.setValue(m_baseView->getXDirection());
        detail->AnchorPoint.setValue(anchorUnscaled);
        detail->Radius.setValue(radiusUnscaled);
        detail->ScaleType.setValue("Custom");
        detail->Scale.setValue(baseScale * m_scaleFactor);
        detail->Caption.setValue(detail->makeCaption());
        page->addView(detail, false);
        detail->X.setValue(TechDrawGui::Rez::appX(snap.scenePos.x()));
        detail->Y.setValue(TechDrawGui::Rez::appX(-snap.scenePos.y()));
    }

    doc->recompute();
    doc->commitTransaction();

    event->accept();
    quit();
}

void HandlerDetailView::keyPressEvent(QKeyEvent* event)
{
    if (event && event->key() == Qt::Key_Escape) {
        quit();
        event->accept();
    }
}

}  // namespace DrawingGui
