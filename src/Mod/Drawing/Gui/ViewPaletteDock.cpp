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

#include <functional>

#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QDrag>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QMimeData>
#include <QMouseEvent>
#include <QPointer>
#include <QSizePolicy>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>

#include <Inventor/SbVec3f.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Drawing/App/TitleBlockBinder.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/Gui/MDIViewPage.h>
#include <Mod/TechDraw/Gui/QGSPage.h>
#include <Mod/TechDraw/Gui/QGVPage.h>
#include <Mod/TechDraw/Gui/Rez.h>
#include <Mod/TechDraw/Gui/ViewProviderPage.h>
#include <Mod/TechDraw/Gui/ViewProviderViewPart.h>

#include "DrawingSnapHelper.h"
#include "HandlerInsertView.h"
#include "HandlerProjectedView.h"
#include "TaskSheetSetup.h"
#include "ViewPaletteDock.h"

namespace DrawingGui
{

namespace
{

constexpr int kCurrent3DOrientationCode = -1;

class DraggablePaletteCard: public QToolButton
{
public:
    DraggablePaletteCard(std::function<QByteArray()> payloadFn, QWidget* parent = nullptr)
        : QToolButton(parent)
        , m_payloadFn(std::move(payloadFn))
    {}

protected:
    void mousePressEvent(QMouseEvent* event) override
    {
        if (event && event->button() == Qt::LeftButton) {
            m_pressPos = event->pos();
            m_dragStarted = false;
        }
        QToolButton::mousePressEvent(event);
    }

    void mouseMoveEvent(QMouseEvent* event) override
    {
        if (event && (event->buttons() & Qt::LeftButton) && !m_dragStarted) {
            if ((event->pos() - m_pressPos).manhattanLength() >= QApplication::startDragDistance()) {
                const QByteArray payload = m_payloadFn ? m_payloadFn() : QByteArray();
                if (!payload.isEmpty()) {
                    m_dragStarted = true;
                    setDown(false);
                    auto* drag = new QDrag(this);
                    auto* mime = new QMimeData();
                    mime->setData(QStringLiteral("application/x-freecad-drawing-view-card"), payload);
                    drag->setMimeData(mime);
                    const QPixmap pm = icon().pixmap(36, 36);
                    if (!pm.isNull()) {
                        drag->setPixmap(pm);
                        drag->setHotSpot(QPoint(pm.width() / 2, pm.height() / 2));
                    }
                    drag->exec(Qt::CopyAction);
                    return;
                }
            }
        }
        QToolButton::mouseMoveEvent(event);
    }

private:
    std::function<QByteArray()> m_payloadFn;
    QPoint m_pressPos;
    bool m_dragStarted {false};
};

}  // namespace

ViewPaletteDock::ViewPaletteDock(QWidget* parent)
    : QWidget(parent)
{
    setObjectName(QStringLiteral("DrawingViewPaletteDock"));
    setWindowTitle(tr("View Palette"));

    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 8, 8, 8);
    root->setSpacing(8);

    auto* srcHeader = new QHBoxLayout();
    srcHeader->addWidget(new QLabel(tr("Model"), this));
    auto* refreshBtn = new QToolButton(this);
    refreshBtn->setIcon(Gui::BitmapFactory().iconFromTheme("view-refresh"));
    refreshBtn->setIconSize(QSize(16, 16));
    refreshBtn->setAutoRaise(true);
    refreshBtn->setFixedSize(26, 26);
    refreshBtn->setToolTip(tr("Refresh model list"));
    connect(refreshBtn, &QToolButton::clicked, this, &ViewPaletteDock::refreshSources);
    srcHeader->addStretch(1);
    srcHeader->addWidget(refreshBtn);
    root->addLayout(srcHeader);

    m_sourceCombo = new QComboBox(this);
    root->addWidget(m_sourceCombo);

    auto* hintLbl = new QLabel(tr("Drag or click a view card to place on sheet"), this);
    hintLbl->setWordWrap(true);
    root->addWidget(hintLbl);

    auto* grid = new QGridLayout();
    grid->setSpacing(6);

    struct OrientationCard
    {
        const char* title;
        const char* iconName;
        int orientationCode;
        int row;
        int col;
    };
    const OrientationCard cards[] = {
        {"Front", "view-front", static_cast<int>(Drawing::StandardOrientation::Front), 0, 0},
        {"Top", "view-top", static_cast<int>(Drawing::StandardOrientation::Top), 0, 1},
        {"Right", "view-right", static_cast<int>(Drawing::StandardOrientation::Right), 1, 0},
        {"Left", "view-left", static_cast<int>(Drawing::StandardOrientation::Left), 1, 1},
        {"Back", "view-rear", static_cast<int>(Drawing::StandardOrientation::Back), 2, 0},
        {"Bottom", "view-bottom", static_cast<int>(Drawing::StandardOrientation::Bottom), 2, 1},
        {"Isometric", "view-isometric", static_cast<int>(Drawing::StandardOrientation::Isometric), 3, 0},
        {"Current 3D", "view-axonometric", kCurrent3DOrientationCode, 3, 1},
    };

    for (const auto& card : cards) {
        const int code = card.orientationCode;
        auto* btn = new DraggablePaletteCard(
            [this, code]() { return buildCardMimePayload(code); },
            this
        );
        btn->setObjectName(QStringLiteral("viewPaletteCard"));
        btn->setText(tr(card.title));
        btn->setIcon(Gui::BitmapFactory().iconFromTheme(card.iconName));
        btn->setIconSize(QSize(30, 30));
        btn->setToolButtonStyle(Qt::ToolButtonTextUnderIcon);
        btn->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        btn->setMinimumHeight(60);
        btn->setCursor(Qt::OpenHandCursor);
        btn->setToolTip(tr("Drag onto sheet or click to place a %1 view").arg(tr(card.title)));
        connect(btn, &QToolButton::clicked, this, [this, code]() {
            if (code == kCurrent3DOrientationCode) {
                startInsertOrientation(Drawing::StandardOrientation::Isometric, true);
            }
            else {
                startInsertOrientation(static_cast<Drawing::StandardOrientation>(code), false);
            }
        });
        grid->addWidget(btn, card.row, card.col);
    }
    root->addLayout(grid);

    m_autoProjectedCheck = new QCheckBox(tr("Auto-start Projected View"), this);
    m_autoProjectedCheck->setChecked(true);
    m_autoProjectedCheck->setToolTip(
        tr("Automatically project orthogonal/isometric views right after placing a base view")
    );
    root->addWidget(m_autoProjectedCheck);

    m_autoCentermarksCheck = new QCheckBox(tr("Auto-insert Hole Centermarks"), this);
    m_autoCentermarksCheck->setChecked(true);
    m_autoCentermarksCheck->setToolTip(
        tr("Show centermarks on circular arcs/holes in newly placed views")
    );
    root->addWidget(m_autoCentermarksCheck);

    root->addStretch(1);

    m_connNewObj = App::GetApplication().signalNewObject.connect(
        [this](const App::DocumentObject&) { refreshSources(); }
    );
    m_connDelObj = App::GetApplication().signalDeletedObject.connect(
        [this](const App::DocumentObject&) { refreshSources(); }
    );
    m_connActiveDoc = App::GetApplication().signalActiveDocument.connect(
        [this](const App::Document&) { refreshSources(); }
    );

    refreshSources();
}

ViewPaletteDock::~ViewPaletteDock() = default;

bool ViewPaletteDock::resolveCurrent3DCameraOrientation(
    Base::Vector3d& outViewDir,
    Base::Vector3d& outXDir
)
{
    Gui::View3DInventor* view3d = nullptr;
    if (auto* mw = Gui::getMainWindow()) {
        if (auto* active = qobject_cast<Gui::View3DInventor*>(mw->activeWindow())) {
            view3d = active;
        }
        else {
            const auto windows = mw->windows();
            for (QWidget* w : windows) {
                if (auto* v3 = qobject_cast<Gui::View3DInventor*>(w)) {
                    view3d = v3;
                    break;
                }
            }
        }
    }
    if (!view3d) {
        return false;
    }

    auto* viewer = view3d->getViewer();
    if (!viewer) {
        return false;
    }

    SbVec3f sbDir = viewer->getViewDirection();
    SbVec3f sbUp = viewer->getUpDirection();
    if (sbDir.length() < 1e-6f || sbUp.length() < 1e-6f) {
        return false;
    }
    sbDir.normalize();
    sbUp.normalize();

    // TechDraw Direction points from object toward viewer (-cameraViewDirection).
    outViewDir = Base::Vector3d(-sbDir[0], -sbDir[1], -sbDir[2]);
    SbVec3f sbRight = sbDir.cross(sbUp);
    if (sbRight.length() < 1e-6f) {
        outXDir = Base::Vector3d(1.0, 0.0, 0.0);
    }
    else {
        sbRight.normalize();
        outXDir = Base::Vector3d(sbRight[0], sbRight[1], sbRight[2]);
    }
    return true;
}

void ViewPaletteDock::refreshSources()
{
    m_sources.clear();
    m_sourceCombo->clear();

    App::Document* doc = App::GetApplication().getActiveDocument();
    if (!doc) {
        return;
    }

    m_sources = SheetSetupDialog::collectDrawableSources(doc);
    for (App::DocumentObject* obj : m_sources) {
        m_sourceCombo->addItem(
            QString::fromUtf8(obj->Label.getValue()),
            QString::fromLatin1(obj->getNameInDocument())
        );
    }
}

App::DocumentObject* ViewPaletteDock::selectedSource() const
{
    const int idx = m_sourceCombo->currentIndex();
    if (idx < 0 || static_cast<std::size_t>(idx) >= m_sources.size()) {
        return nullptr;
    }
    return m_sources[static_cast<std::size_t>(idx)];
}

bool ViewPaletteDock::autoStartProjectedEnabled() const
{
    return m_autoProjectedCheck && m_autoProjectedCheck->isChecked();
}

bool ViewPaletteDock::autoCentermarksEnabled() const
{
    return m_autoCentermarksCheck && m_autoCentermarksCheck->isChecked();
}

QByteArray ViewPaletteDock::buildCardMimePayload(int orientationCode) const
{
    App::DocumentObject* src = selectedSource();
    if (!src || !src->getDocument()) {
        return {};
    }
    QJsonObject obj;
    obj.insert(QStringLiteral("doc"), QString::fromLatin1(src->getDocument()->getName()));
    obj.insert(QStringLiteral("source"), QString::fromLatin1(src->getNameInDocument()));
    obj.insert(QStringLiteral("orientation"), orientationCode);
    obj.insert(QStringLiteral("autoProject"), autoStartProjectedEnabled());
    obj.insert(QStringLiteral("autoCentermarks"), autoCentermarksEnabled());
    return QJsonDocument(obj).toJson(QJsonDocument::Compact);
}

void ViewPaletteDock::startInsertOrientation(
    Drawing::StandardOrientation orientation,
    bool current3D
)
{
    App::DocumentObject* src = selectedSource();
    if (!src) {
        refreshSources();
        src = selectedSource();
    }
    if (!src) {
        if (auto* mw = Gui::getMainWindow()) {
            mw->showMessage(tr("No 3D Body, Part, or Assembly found in the active document"), 4000);
        }
        return;
    }

    auto* mw = Gui::getMainWindow();
    auto* mdiPage = mw ? qobject_cast<TechDrawGui::MDIViewPage*>(mw->activeWindow()) : nullptr;
    if (!mdiPage || !mdiPage->getViewProviderPage()) {
        if (mw) {
            mw->showMessage(tr("Open or create a Drawing sheet first"), 4000);
        }
        return;
    }

    TechDrawGui::QGVPage* gvPage = mdiPage->getViewProviderPage()->getQGVPage();
    if (!gvPage) {
        return;
    }

    auto* handler = new HandlerInsertView(
        src,
        orientation,
        autoStartProjectedEnabled(),
        autoCentermarksEnabled()
    );
    if (current3D) {
        Base::Vector3d dir(1.0, -1.0, 1.0);
        Base::Vector3d xDir(1.0, 1.0, 0.0);
        resolveCurrent3DCameraOrientation(dir, xDir);
        handler->setCustomDirection(dir, xDir, "Current 3D");
    }
    gvPage->activateHandler(handler);
}

void ViewPaletteDock::handleDroppedViewCard(
    TechDrawGui::QGVPage* pageView,
    const QByteArray& payload,
    const QPointF& scenePos
)
{
    if (!pageView) {
        return;
    }
    TechDraw::DrawPage* page = pageView->getDrawPage();
    if (!page || !page->getDocument()) {
        return;
    }

    const QJsonDocument jsonDoc = QJsonDocument::fromJson(payload);
    if (!jsonDoc.isObject()) {
        return;
    }
    const QJsonObject obj = jsonDoc.object();
    const QString docName = obj.value(QStringLiteral("doc")).toString();
    const QString srcName = obj.value(QStringLiteral("source")).toString();
    const int orientCode = obj.value(QStringLiteral("orientation")).toInt(0);
    const bool autoProject = obj.value(QStringLiteral("autoProject")).toBool(true);
    const bool autoCentermarks = obj.value(QStringLiteral("autoCentermarks")).toBool(true);

    App::Document* srcDoc = docName.isEmpty()
        ? page->getDocument()
        : App::GetApplication().getDocument(docName.toLatin1().constData());
    if (!srcDoc) {
        srcDoc = page->getDocument();
    }
    App::DocumentObject* source = srcDoc->getObject(srcName.toLatin1().constData());
    if (!source) {
        return;
    }

    std::string label;
    Base::Vector3d dir;
    Base::Vector3d xDir;
    if (orientCode == kCurrent3DOrientationCode) {
        label = "Current 3D";
        dir = Base::Vector3d(1.0, -1.0, 1.0);
        xDir = Base::Vector3d(1.0, 1.0, 0.0);
        resolveCurrent3DCameraOrientation(dir, xDir);
    }
    else {
        const auto orient = Drawing::ProjectionMath::standardOrientation(
            static_cast<Drawing::StandardOrientation>(orientCode)
        );
        label = orient.label;
        dir = orient.direction;
        xDir = orient.xDirection;
    }

    // Snap dropped view cleanly to sheet centerlines / margins / neighbor view alignment
    const SnapResult snap = DrawingSnapHelper::snapToSheetAndViews(
        page,
        pageView->getScene(),
        scenePos,
        TechDrawGui::Rez::guiX(25.0),
        TechDrawGui::Rez::guiX(20.0)
    );
    const double pageX = TechDrawGui::Rez::appX(snap.scenePos.x());
    const double pageY = TechDrawGui::Rez::appX(-snap.scenePos.y());

    App::Document* doc = page->getDocument();
    doc->openTransaction("Drop View from Palette");
    auto* newView = doc->addObject<TechDraw::DrawViewPart>("View");
    if (newView) {
        newView->Label.setValue(label);
        newView->Source.setValues({source});
        newView->Direction.setValue(dir);
        newView->XDirection.setValue(xDir);
        newView->ScaleType.setValue("Page");
        page->addView(newView, false);
        newView->X.setValue(pageX);
        newView->Y.setValue(pageY);

        if (autoCentermarks && Gui::Application::Instance) {
            if (auto* vp = dynamic_cast<TechDrawGui::ViewProviderViewPart*>(
                    Gui::Application::Instance->getViewProvider(newView)
                )) {
                vp->ArcCenterMarks.setValue(true);
            }
        }
    }
    doc->recompute();
    Drawing::TitleBlockBinder::bindTitleBlock(page, source, false);
    doc->commitTransaction();

    if (autoProject && newView) {
        QPointer<TechDrawGui::QGVPage> targetPage(pageView);
        QTimer::singleShot(0, targetPage, [targetPage, newView]() {
            if (targetPage && newView) {
                targetPage->activateHandler(new HandlerProjectedView(newView));
            }
        });
    }
}

}  // namespace DrawingGui
