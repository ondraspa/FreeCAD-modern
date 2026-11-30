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

#include <QHBoxLayout>
#include <QInputDialog>
#include <QLabel>
#include <QMenu>
#include <QTabBar>
#include <QTimer>
#include <QToolBar>
#include <QToolButton>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Gui/Application.h>
#include <Gui/Document.h>
#include <Mod/Drawing/App/TitleBlockBinder.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/Gui/MDIViewPage.h>
#include <Mod/TechDraw/Gui/ViewProviderPage.h>

#include "SheetTabBar.h"
#include "TaskSheetSetup.h"

namespace DrawingGui
{

SheetTabBar::SheetTabBar(TechDrawGui::MDIViewPage* pageView, QWidget* parent)
    : QFrame(parent)
    , m_pageView(pageView)
{
    setObjectName(QStringLiteral("DrawingSheetTabBar"));
    setFrameShape(QFrame::NoFrame);
    setAttribute(Qt::WA_StyledBackground, true);
    setFixedHeight(28);

    auto* layout = new QHBoxLayout(this);
    layout->setContentsMargins(6, 0, 10, 0);
    layout->setSpacing(4);

    m_tabBar = new QTabBar(this);
    m_tabBar->setExpanding(false);
    m_tabBar->setDrawBase(false);
    m_tabBar->setDocumentMode(true);
    m_tabBar->setUsesScrollButtons(true);
    m_tabBar->setContextMenuPolicy(Qt::CustomContextMenu);
    connect(m_tabBar, &QTabBar::tabBarClicked, this, &SheetTabBar::onTabClicked);
    connect(
        m_tabBar,
        &QTabBar::customContextMenuRequested,
        this,
        &SheetTabBar::onContextMenuRequested
    );
    layout->addWidget(m_tabBar);

    m_addButton = new QToolButton(this);
    m_addButton->setObjectName(QStringLiteral("sheetTabAddButton"));
    m_addButton->setText(QStringLiteral("+"));
    m_addButton->setToolTip(tr("Adds a new drawing sheet"));
    m_addButton->setAutoRaise(true);
    m_addButton->setCursor(Qt::PointingHandCursor);
    connect(m_addButton, &QToolButton::clicked, this, &SheetTabBar::onAddSheetClicked);
    layout->addWidget(m_addButton);

    layout->addStretch(1);

    m_scaleLabel = new QLabel(this);
    m_scaleLabel->setObjectName(QStringLiteral("sheetTabScaleLabel"));
    layout->addWidget(m_scaleLabel);

    m_connNewObj = App::GetApplication().signalNewObject.connect(
        [this](const App::DocumentObject& obj) {
            if (obj.isDerivedFrom<TechDraw::DrawPage>()) {
                scheduleRebuild();
            }
        }
    );
    m_connDelObj = App::GetApplication().signalDeletedObject.connect(
        [this](const App::DocumentObject& obj) {
            if (obj.isDerivedFrom<TechDraw::DrawPage>()) {
                scheduleRebuild();
            }
        }
    );
    m_connRelabelObj = App::GetApplication().signalRelabelObject.connect(
        [this](const App::DocumentObject& obj) {
            if (obj.isDerivedFrom<TechDraw::DrawPage>()) {
                scheduleRebuild();
            }
        }
    );
    m_connChangedObj = App::GetApplication().signalChangedObject.connect(
        [this](const App::DocumentObject& obj, const App::Property& prop) {
            if (obj.isDerivedFrom<TechDraw::DrawPage>() && prop.getName()
                && std::string(prop.getName()) == "Scale") {
                scheduleRebuild();
            }
        }
    );

    rebuildTabs();
}

SheetTabBar::~SheetTabBar() = default;

SheetTabBar* SheetTabBar::ensureInstalled(Gui::MDIView* view)
{
    auto* mdiPage = qobject_cast<TechDrawGui::MDIViewPage*>(view);
    if (!mdiPage) {
        return nullptr;
    }

    if (auto* existing = mdiPage->findChild<SheetTabBar*>(QStringLiteral("DrawingSheetTabBar"))) {
        existing->rebuildTabs();
        return existing;
    }

    auto* hostBar = new QToolBar(tr("Sheets"), mdiPage);
    hostBar->setObjectName(QStringLiteral("DrawingSheetTabToolBar"));
    hostBar->setMovable(false);
    hostBar->setFloatable(false);
    hostBar->setAllowedAreas(Qt::BottomToolBarArea);
    hostBar->setContextMenuPolicy(Qt::PreventContextMenu);
    hostBar->setContentsMargins(0, 0, 0, 0);
    if (hostBar->layout()) {
        hostBar->layout()->setContentsMargins(0, 0, 0, 0);
        hostBar->layout()->setSpacing(0);
    }

    auto* strip = new SheetTabBar(mdiPage, hostBar);
    strip->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    hostBar->addWidget(strip);
    mdiPage->addToolBar(Qt::BottomToolBarArea, hostBar);
    hostBar->show();
    return strip;
}

void SheetTabBar::scheduleRebuild()
{
    if (m_rebuildScheduled) {
        return;
    }
    m_rebuildScheduled = true;
    QTimer::singleShot(0, this, [this]() {
        m_rebuildScheduled = false;
        rebuildTabs();
    });
}

void SheetTabBar::rebuildTabs()
{
    if (!m_pageView || !m_pageView->getViewProviderPage()) {
        return;
    }
    TechDraw::DrawPage* currentPage = m_pageView->getViewProviderPage()->getDrawPage();
    if (!currentPage || !currentPage->getDocument()) {
        return;
    }

    App::Document* doc = currentPage->getDocument();
    const auto pages = doc->getObjectsOfType(TechDraw::DrawPage::getClassTypeId());

    m_updatingTabs = true;
    while (m_tabBar->count() > 0) {
        m_tabBar->removeTab(0);
    }

    int activeIdx = 0;
    for (std::size_t i = 0; i < pages.size(); ++i) {
        auto* page = dynamic_cast<TechDraw::DrawPage*>(pages[i]);
        if (!page) {
            continue;
        }
        const int idx = m_tabBar->addTab(QString::fromUtf8(page->Label.getValue()));
        m_tabBar->setTabData(idx, QString::fromUtf8(page->getNameInDocument()));
        if (page == currentPage) {
            activeIdx = idx;
        }
    }
    if (m_tabBar->count() > 0) {
        m_tabBar->setCurrentIndex(activeIdx);
    }
    m_updatingTabs = false;

    const QString scaleStr = QString::fromStdString(
        Drawing::TitleBlockBinder::formatScaleRatio(currentPage->Scale.getValue())
    );
    m_scaleLabel->setText(tr("Scale %1").arg(scaleStr));
}

TechDraw::DrawPage* SheetTabBar::pageAtTab(int index) const
{
    if (!m_pageView || !m_pageView->getViewProviderPage() || index < 0 || index >= m_tabBar->count()) {
        return nullptr;
    }
    TechDraw::DrawPage* currentPage = m_pageView->getViewProviderPage()->getDrawPage();
    App::Document* doc = currentPage ? currentPage->getDocument() : nullptr;
    if (!doc) {
        return nullptr;
    }
    const std::string name = m_tabBar->tabData(index).toString().toStdString();
    return dynamic_cast<TechDraw::DrawPage*>(doc->getObject(name.c_str()));
}

void SheetTabBar::onTabClicked(int index)
{
    if (m_updatingTabs) {
        return;
    }
    TechDraw::DrawPage* page = pageAtTab(index);
    if (!page || !page->getDocument() || !Gui::Application::Instance) {
        return;
    }
    if (Gui::Document* gdoc = Gui::Application::Instance->getDocument(page->getDocument())) {
        if (auto* vp = dynamic_cast<TechDrawGui::ViewProviderPage*>(gdoc->getViewProvider(page))) {
            vp->show();
            if (auto* mdi = vp->getMDIViewPage()) {
                SheetTabBar::ensureInstalled(mdi);
            }
        }
    }
}

void SheetTabBar::onAddSheetClicked()
{
    if (!m_pageView || !m_pageView->getViewProviderPage()) {
        return;
    }
    TechDraw::DrawPage* currentPage = m_pageView->getViewProviderPage()->getDrawPage();
    App::Document* doc = currentPage ? currentPage->getDocument() : App::GetApplication().getActiveDocument();
    if (!doc) {
        return;
    }

    SheetSetupDialog dlg(doc, nullptr, nullptr, this);
    if (dlg.exec() == QDialog::Accepted) {
        TechDraw::DrawPage* created = SheetSetupDialog::createSheet(doc, dlg.result());
        if (created && Gui::Application::Instance) {
            if (Gui::Document* gdoc = Gui::Application::Instance->getDocument(doc)) {
                if (auto* vp
                    = dynamic_cast<TechDrawGui::ViewProviderPage*>(gdoc->getViewProvider(created))) {
                    vp->show();
                    if (auto* mdi = vp->getMDIViewPage()) {
                        SheetTabBar::ensureInstalled(mdi);
                    }
                }
            }
        }
        rebuildTabs();
    }
}

void SheetTabBar::onContextMenuRequested(const QPoint& pos)
{
    const int idx = m_tabBar->tabAt(pos);
    TechDraw::DrawPage* page = pageAtTab(idx);
    if (!page || !page->getDocument()) {
        return;
    }

    QMenu menu(this);
    QAction* actProps = menu.addAction(tr("Sheet Properties…"));
    QAction* actRename = menu.addAction(tr("Rename Sheet…"));
    menu.addSeparator();
    QAction* actDelete = menu.addAction(tr("Delete Sheet"));

    QAction* chosen = menu.exec(m_tabBar->mapToGlobal(pos));
    if (chosen == actProps) {
        SheetSetupDialog dlg(page->getDocument(), page, nullptr, this);
        if (dlg.exec() == QDialog::Accepted) {
            SheetSetupDialog::applyPropertiesToSheet(page, dlg.result());
            rebuildTabs();
        }
    }
    else if (chosen == actRename) {
        bool ok = false;
        const QString newName = QInputDialog::getText(
            this,
            tr("Rename Sheet"),
            tr("Sheet name"),
            QLineEdit::Normal,
            QString::fromUtf8(page->Label.getValue()),
            &ok
        );
        if (ok && !newName.trimmed().isEmpty()) {
            page->getDocument()->openTransaction("Rename Sheet");
            page->Label.setValue(newName.trimmed().toUtf8().constData());
            Drawing::TitleBlockBinder::bindTitleBlock(page, nullptr, false);
            page->getDocument()->recompute();
            page->getDocument()->commitTransaction();
            rebuildTabs();
        }
    }
    else if (chosen == actDelete) {
        App::Document* doc = page->getDocument();
        doc->openTransaction("Delete Sheet");
        doc->removeObject(page->getNameInDocument());
        Drawing::TitleBlockBinder::refreshAllPagesInDocument(doc);
        doc->recompute();
        doc->commitTransaction();
    }
}

}  // namespace DrawingGui
