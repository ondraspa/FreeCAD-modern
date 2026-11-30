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

#include <QBrush>
#include <QCheckBox>
#include <QColor>
#include <QComboBox>
#include <QDoubleSpinBox>
#include <QFormLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPen>
#include <QPointer>
#include <QTimer>
#include <QVBoxLayout>
#include <QWidget>

#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Base/BoundBox.h>
#include <Gui/Application.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/TaskView/TaskDialog.h>
#include <Gui/TaskView/TaskView.h>
#include <Mod/Drawing/App/TitleBlockBinder.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/Gui/QGSPage.h>
#include <Mod/TechDraw/Gui/QGVPage.h>
#include <Mod/TechDraw/Gui/Rez.h>
#include <Mod/TechDraw/Gui/ViewProviderViewPart.h>
#include <Mod/TechDraw/Gui/ZVALUE.h>

#include "HandlerInsertView.h"
#include "HandlerProjectedView.h"
#include "ViewPaletteDock.h"

namespace DrawingGui
{

namespace
{

Base::BoundBox3d sourceBoundBox(App::DocumentObject* obj)
{
    Base::BoundBox3d bb;
    if (!obj) {
        return bb;
    }
    if (auto* pf = dynamic_cast<Part::Feature*>(obj)) {
        if (!pf->Shape.getValue().IsNull()) {
            return pf->Shape.getBoundingBox();
        }
    }
    for (App::DocumentObject* child : obj->getOutListRecursive()) {
        if (auto* pf = dynamic_cast<Part::Feature*>(child)) {
            if (!pf->Shape.getValue().IsNull()) {
                bb.Add(pf->Shape.getBoundingBox());
            }
        }
    }
    return bb;
}

}  // namespace

class TaskInsertViewOptions: public Gui::TaskView::TaskDialog
{
public:
    TaskInsertViewOptions(
        HandlerInsertView* handler,
        Drawing::StandardOrientation initialOrient,
        bool isCurrent3D,
        double pageScale,
        bool showHidden,
        bool showTangent,
        bool autoProjected,
        bool autoCentermarks
    )
        : m_handler(handler)
    {
        auto* box = new Gui::TaskView::TaskBox(
            QPixmap(),
            QObject::tr("Model View Properties"),
            true,
            nullptr
        );
        auto* body = new QWidget(box);
        auto* form = new QFormLayout(body);
        form->setContentsMargins(6, 6, 6, 6);
        form->setSpacing(6);

        auto* orientCombo = new QComboBox(body);
        orientCombo->addItem(QObject::tr("Front"), static_cast<int>(Drawing::StandardOrientation::Front));
        orientCombo->addItem(QObject::tr("Top"), static_cast<int>(Drawing::StandardOrientation::Top));
        orientCombo->addItem(QObject::tr("Right"), static_cast<int>(Drawing::StandardOrientation::Right));
        orientCombo->addItem(QObject::tr("Left"), static_cast<int>(Drawing::StandardOrientation::Left));
        orientCombo->addItem(QObject::tr("Back"), static_cast<int>(Drawing::StandardOrientation::Back));
        orientCombo->addItem(QObject::tr("Bottom"), static_cast<int>(Drawing::StandardOrientation::Bottom));
        orientCombo->addItem(QObject::tr("Isometric"), static_cast<int>(Drawing::StandardOrientation::Isometric));
        orientCombo->addItem(QObject::tr("Current 3D"), -1);
        if (isCurrent3D) {
            orientCombo->setCurrentIndex(7);
        }
        else {
            const int idx = orientCombo->findData(static_cast<int>(initialOrient));
            if (idx >= 0) {
                orientCombo->setCurrentIndex(idx);
            }
        }
        form->addRow(QObject::tr("Orientation"), orientCombo);

        auto* useSheetScaleChk = new QCheckBox(QObject::tr("Use sheet scale"), body);
        useSheetScaleChk->setChecked(true);
        form->addRow(useSheetScaleChk);

        auto* customScaleSpin = new QDoubleSpinBox(body);
        customScaleSpin->setRange(0.01, 50.0);
        customScaleSpin->setDecimals(3);
        customScaleSpin->setSingleStep(0.1);
        customScaleSpin->setValue(std::max(0.01, pageScale));
        customScaleSpin->setEnabled(false);
        form->addRow(QObject::tr("Custom scale"), customScaleSpin);

        auto* hiddenChk = new QCheckBox(QObject::tr("Show hidden lines"), body);
        hiddenChk->setChecked(showHidden);
        form->addRow(hiddenChk);

        auto* tangentChk = new QCheckBox(QObject::tr("Show tangent edges"), body);
        tangentChk->setChecked(showTangent);
        form->addRow(tangentChk);

        auto* centerChk = new QCheckBox(QObject::tr("Auto-insert hole centermarks"), body);
        centerChk->setChecked(autoCentermarks);
        form->addRow(centerChk);

        auto* projChk = new QCheckBox(QObject::tr("Auto-start projected view"), body);
        projChk->setChecked(autoProjected);
        form->addRow(projChk);

        auto* hint = new QLabel(
            QObject::tr("Click sheet to place view • Hold Alt to bypass snap • R/Tab cycles view"),
            body
        );
        hint->setWordWrap(true);
        form->addRow(hint);

        box->groupLayout()->addWidget(body);
        Content.push_back(box);

        QObject::connect(orientCombo, QOverload<int>::of(&QComboBox::currentIndexChanged), body,
                         [this, orientCombo](int idx) {
                             if (!m_handler) {
                                 return;
                             }
                             const int val = orientCombo->itemData(idx).toInt();
                             if (val < 0) {
                                 Base::Vector3d dir(1.0, -1.0, 1.0);
                                 Base::Vector3d xDir(1.0, 1.0, 0.0);
                                 ViewPaletteDock::resolveCurrent3DCameraOrientation(dir, xDir);
                                 m_handler->setCustomDirection(dir, xDir, "Current 3D");
                             }
                             else {
                                 m_handler->setOrientation(
                                     static_cast<Drawing::StandardOrientation>(val)
                                 );
                             }
                         });

        QObject::connect(useSheetScaleChk, &QCheckBox::toggled, body,
                         [this, customScaleSpin](bool checked) {
                             customScaleSpin->setEnabled(!checked);
                             if (m_handler) {
                                 m_handler->setUseSheetScale(checked);
                             }
                         });

        QObject::connect(customScaleSpin, QOverload<double>::of(&QDoubleSpinBox::valueChanged), body,
                         [this](double val) {
                             if (m_handler) {
                                 m_handler->setCustomScale(val);
                             }
                         });

        QObject::connect(hiddenChk, &QCheckBox::toggled, body, [this](bool checked) {
            if (m_handler) {
                m_handler->setShowHiddenLines(checked);
            }
        });
        QObject::connect(tangentChk, &QCheckBox::toggled, body, [this](bool checked) {
            if (m_handler) {
                m_handler->setShowTangentEdges(checked);
            }
        });
        QObject::connect(centerChk, &QCheckBox::toggled, body, [this](bool checked) {
            if (m_handler) {
                m_handler->setEnableCentermarks(checked);
            }
        });
        QObject::connect(projChk, &QCheckBox::toggled, body, [this](bool checked) {
            if (m_handler) {
                m_handler->setAutoStartProjected(checked);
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
            HandlerInsertView* h = m_handler;
            m_handler = nullptr;
            h->quit();
        }
        return true;
    }

private:
    HandlerInsertView* m_handler {nullptr};
};

HandlerInsertView::HandlerInsertView(
    App::DocumentObject* source,
    Drawing::StandardOrientation orientation,
    bool autoStartProjected,
    bool enableCentermarks
)
    : m_source(source)
    , m_orientation(orientation)
    , m_autoStartProjected(autoStartProjected)
    , m_enableCentermarks(enableCentermarks)
{}

HandlerInsertView::~HandlerInsertView()
{
    closePropertyManager();
    clearPreview();
}

void HandlerInsertView::setCustomDirection(
    const Base::Vector3d& viewDir,
    const Base::Vector3d& xDir,
    const std::string& label
)
{
    m_useCustomDirection = true;
    m_customDir = viewDir;
    m_customXDir = xDir;
    m_customLabel = label.empty() ? std::string("Current 3D") : label;
    computePreviewSizeScene();
    updatePreviewAt(m_lastScenePos);
}

void HandlerInsertView::setOrientation(Drawing::StandardOrientation orientation)
{
    m_useCustomDirection = false;
    m_orientation = orientation;
    computePreviewSizeScene();
    updatePreviewAt(m_lastScenePos);
}

void HandlerInsertView::setUseSheetScale(bool useSheet)
{
    m_useSheetScale = useSheet;
    computePreviewSizeScene();
    updatePreviewAt(m_lastScenePos);
}

void HandlerInsertView::setCustomScale(double scale)
{
    m_customScale = std::clamp(scale, 0.01, 50.0);
    computePreviewSizeScene();
    updatePreviewAt(m_lastScenePos);
}

void HandlerInsertView::setShowHiddenLines(bool show)
{
    m_showHiddenLines = show;
}

void HandlerInsertView::setShowTangentEdges(bool show)
{
    m_showTangentEdges = show;
}

void HandlerInsertView::setAutoStartProjected(bool enabled)
{
    m_autoStartProjected = enabled;
}

void HandlerInsertView::setEnableCentermarks(bool enabled)
{
    m_enableCentermarks = enabled;
}

void HandlerInsertView::openPropertyManager()
{
    if (m_taskDialog || Gui::Control().activeDialog() != nullptr) {
        return;
    }
    TechDraw::DrawPage* page = getPage();
    m_ownerDoc = page ? page->getDocument() : nullptr;
    const double pageScale = page ? page->Scale.getValue() : 1.0;
    m_customScale = std::max(0.01, pageScale);

    m_taskDialog = new TaskInsertViewOptions(
        this,
        m_orientation,
        m_useCustomDirection,
        pageScale,
        m_showHiddenLines,
        m_showTangentEdges,
        m_autoStartProjected,
        m_enableCentermarks
    );
    Gui::Control().showDialog(m_taskDialog, m_ownerDoc);
}

void HandlerInsertView::closePropertyManager()
{
    if (!m_taskDialog) {
        return;
    }
    m_taskDialog->detachHandler();
    TaskInsertViewOptions* dlg = m_taskDialog;
    m_taskDialog = nullptr;
    if (Gui::Control().activeDialog() == dlg) {
        Gui::Control().closeDialog(m_ownerDoc);
    }
}

void HandlerInsertView::activated()
{
    if (!viewPage || !viewPage->getScene() || !m_source) {
        quit();
        return;
    }

    computePreviewSizeScene();

    auto* scene = viewPage->getScene();
    m_ghostRect = new QGraphicsRectItem();
    QPen pen(QColor(37, 99, 235), 2.0, Qt::DashLine);
    pen.setCosmetic(true);
    m_ghostRect->setPen(pen);
    m_ghostRect->setBrush(QBrush(QColor(59, 130, 246, 36)));
    m_ghostRect->setZValue(ZVALUE::TRACKER);
    scene->addItem(m_ghostRect);

    m_ghostLabel = new QGraphicsSimpleTextItem();
    m_ghostLabel->setBrush(QBrush(QColor(37, 99, 235)));
    m_ghostLabel->setZValue(ZVALUE::TRACKER + 1);
    scene->addItem(m_ghostLabel);

    m_snapOverlay.attachToScene(scene);
    openPropertyManager();

    setWidgetCursor(Qt::CrossCursor);
    if (auto* mw = Gui::getMainWindow()) {
        const std::string lbl = m_useCustomDirection
            ? m_customLabel
            : Drawing::ProjectionMath::standardOrientation(m_orientation).label;
        mw->showMessage(
            QObject::tr("Click to place %1 view • Snaps to sheet margins & views (hold Alt to bypass) • Esc to cancel")
                .arg(QString::fromStdString(lbl)),
            5000
        );
    }

    const QPoint localCursor = viewPage->mapFromGlobal(QCursor::pos());
    updatePreviewAt(viewPage->mapToScene(localCursor));
}

void HandlerInsertView::deactivated()
{
    closePropertyManager();
    clearPreview();
    if (viewPage) {
        viewPage->resetCursor();
    }
}

void HandlerInsertView::clearPreview()
{
    m_snapOverlay.clear();
    if (m_ghostRect) {
        if (m_ghostRect->scene()) {
            m_ghostRect->scene()->removeItem(m_ghostRect);
        }
        delete m_ghostRect;
        m_ghostRect = nullptr;
    }
    if (m_ghostLabel) {
        if (m_ghostLabel->scene()) {
            m_ghostLabel->scene()->removeItem(m_ghostLabel);
        }
        delete m_ghostLabel;
        m_ghostLabel = nullptr;
    }
}

void HandlerInsertView::computePreviewSizeScene()
{
    TechDraw::DrawPage* page = getPage();
    const double scale = m_useSheetScale ? (page ? page->Scale.getValue() : 1.0) : m_customScale;

    double wMm = 60.0;
    double hMm = 45.0;
    const Base::BoundBox3d bb = sourceBoundBox(m_source);
    if (bb.IsValid()) {
        const double lx = std::max(1.0, bb.LengthX());
        const double ly = std::max(1.0, bb.LengthY());
        const double lz = std::max(1.0, bb.LengthZ());
        if (m_useCustomDirection) {
            wMm = std::max(lx, ly) * scale * 1.15;
            hMm = std::max(lz, std::min(lx, ly)) * scale * 1.15;
        }
        else {
            switch (m_orientation) {
                case Drawing::StandardOrientation::Front:
                case Drawing::StandardOrientation::Back:
                    wMm = lx * scale;
                    hMm = lz * scale;
                    break;
                case Drawing::StandardOrientation::Top:
                case Drawing::StandardOrientation::Bottom:
                    wMm = lx * scale;
                    hMm = ly * scale;
                    break;
                case Drawing::StandardOrientation::Left:
                case Drawing::StandardOrientation::Right:
                    wMm = ly * scale;
                    hMm = lz * scale;
                    break;
                case Drawing::StandardOrientation::Isometric:
                    wMm = std::max(lx, ly) * scale * 1.15;
                    hMm = std::max(lz, std::min(lx, ly)) * scale * 1.15;
                    break;
            }
        }
    }

    m_previewWidthScene = TechDrawGui::Rez::guiX(std::clamp(wMm, 16.0, 260.0));
    m_previewHeightScene = TechDrawGui::Rez::guiX(std::clamp(hMm, 16.0, 220.0));
}

void HandlerInsertView::updatePreviewAt(const QPointF& scenePos)
{
    m_lastScenePos = scenePos;
    if (!m_ghostRect || !m_ghostLabel) {
        return;
    }

    const SnapResult snap = DrawingSnapHelper::snapToSheetAndViews(
        getPage(),
        viewPage ? viewPage->getScene() : nullptr,
        scenePos,
        m_previewWidthScene * 0.5,
        m_previewHeightScene * 0.5
    );
    m_snappedScenePos = snap.scenePos;
    m_snapOverlay.update(snap);

    m_ghostRect->setRect(
        m_snappedScenePos.x() - m_previewWidthScene * 0.5,
        m_snappedScenePos.y() - m_previewHeightScene * 0.5,
        m_previewWidthScene,
        m_previewHeightScene
    );

    const std::string lbl = m_useCustomDirection
        ? m_customLabel
        : Drawing::ProjectionMath::standardOrientation(m_orientation).label;
    const TechDraw::DrawPage* page = getPage();
    const double activeScale = m_useSheetScale ? (page ? page->Scale.getValue() : 1.0) : m_customScale;
    const QString scaleStr
        = QString::fromStdString(Drawing::TitleBlockBinder::formatScaleRatio(activeScale));
    m_ghostLabel->setText(
        QStringLiteral("%1 (%2)").arg(QString::fromStdString(lbl), scaleStr)
    );
    QFont font = m_ghostLabel->font();
    font.setPointSizeF(32.0);
    m_ghostLabel->setFont(font);
    m_ghostLabel->setPos(
        m_snappedScenePos.x() - m_previewWidthScene * 0.5,
        m_snappedScenePos.y() - m_previewHeightScene * 0.5 - 52.0
    );
}

void HandlerInsertView::cycleOrientation()
{
    m_useCustomDirection = false;
    static constexpr Drawing::StandardOrientation kOrder[] = {
        Drawing::StandardOrientation::Front,
        Drawing::StandardOrientation::Top,
        Drawing::StandardOrientation::Right,
        Drawing::StandardOrientation::Left,
        Drawing::StandardOrientation::Back,
        Drawing::StandardOrientation::Bottom,
        Drawing::StandardOrientation::Isometric,
    };
    for (std::size_t i = 0; i < std::size(kOrder); ++i) {
        if (kOrder[i] == m_orientation) {
            m_orientation = kOrder[(i + 1) % std::size(kOrder)];
            break;
        }
    }
    computePreviewSizeScene();
    updatePreviewAt(m_lastScenePos);
}

void HandlerInsertView::mouseMoveEvent(QMouseEvent* event)
{
    if (!viewPage || !event) {
        return;
    }
    updatePreviewAt(viewPage->mapToScene(event->pos()));
    event->accept();
}

void HandlerInsertView::mouseReleaseEvent(QMouseEvent* event)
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

    TechDraw::DrawPage* page = getPage();
    if (!page || !page->getDocument() || !m_source) {
        quit();
        return;
    }

    updatePreviewAt(viewPage->mapToScene(event->pos()));
    const double pageX = TechDrawGui::Rez::appX(m_snappedScenePos.x());
    const double pageY = TechDrawGui::Rez::appX(-m_snappedScenePos.y());

    App::Document* doc = page->getDocument();
    const auto stdOrient = Drawing::ProjectionMath::standardOrientation(m_orientation);
    const std::string label = m_useCustomDirection ? m_customLabel : stdOrient.label;
    const Base::Vector3d dir = m_useCustomDirection ? m_customDir : stdOrient.direction;
    const Base::Vector3d xDir = m_useCustomDirection ? m_customXDir : stdOrient.xDirection;

    doc->openTransaction("Insert Model View");
    auto* newView = doc->addObject<TechDraw::DrawViewPart>("View");
    if (newView) {
        newView->Label.setValue(label);
        newView->Source.setValues({m_source});
        newView->Direction.setValue(dir);
        newView->XDirection.setValue(xDir);
        if (m_useSheetScale) {
            newView->ScaleType.setValue("Page");
        }
        else {
            newView->ScaleType.setValue("Custom");
            newView->Scale.setValue(m_customScale);
        }
        newView->HardHidden.setValue(m_showHiddenLines);
        newView->SmoothVisible.setValue(m_showTangentEdges);
        newView->SeamVisible.setValue(m_showTangentEdges);
        page->addView(newView, false);
        newView->X.setValue(pageX);
        newView->Y.setValue(pageY);

        if (m_enableCentermarks && Gui::Application::Instance) {
            if (auto* vp = dynamic_cast<TechDrawGui::ViewProviderViewPart*>(
                    Gui::Application::Instance->getViewProvider(newView)
                )) {
                vp->ArcCenterMarks.setValue(true);
            }
        }
    }
    doc->recompute();
    Drawing::TitleBlockBinder::bindTitleBlock(page, m_source, false);
    doc->commitTransaction();

    event->accept();

    const bool autoProject = m_autoStartProjected && newView != nullptr;
    QPointer<TechDrawGui::QGVPage> targetPage(viewPage);
    quit();

    // Auto-start Projected View smoothly right after placing the base view!
    if (autoProject && targetPage) {
        QTimer::singleShot(0, targetPage, [targetPage, newView]() {
            if (targetPage && newView) {
                targetPage->activateHandler(new HandlerProjectedView(newView));
            }
        });
    }
}

void HandlerInsertView::keyPressEvent(QKeyEvent* event)
{
    if (!event) {
        return;
    }
    if (event->key() == Qt::Key_R || event->key() == Qt::Key_Tab) {
        cycleOrientation();
        event->accept();
        return;
    }
    if (event->key() == Qt::Key_Escape) {
        quit();
        event->accept();
        return;
    }
}

}  // namespace DrawingGui
