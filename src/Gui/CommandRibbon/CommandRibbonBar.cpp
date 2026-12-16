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

#include <QAction>
#include <QCoreApplication>
#include <QEvent>
#include <QFrame>
#include <QHBoxLayout>
#include <QLabel>
#include <QMenu>
#include <QScrollArea>
#include <QSignalBlocker>
#include <QTabBar>
#include <QTimer>
#include <QToolBar>
#include <QToolButton>
#include <QVBoxLayout>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/PropertyStandard.h>
#include <Base/Parameter.h>
#include <Base/Type.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/Dialogs/DlgPreferencesImp.h>
#include <Gui/Document.h>
#include <Gui/MDIView.h>
#include <Gui/MainWindow.h>
#include <Gui/ToolBarManager.h>
#include <Gui/View3DInventor.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Gui/WorkbenchManager.h>

#include "CommandRibbonBar.h"

namespace Gui
{

namespace
{

constexpr int kQuickAccessIconPx = 16;
constexpr int kLargeRibbonIconPx = 22;
constexpr int kCompactRibbonIconPx = 16;
constexpr int kCompactRowsPerColumn = 3;
constexpr int kRibbonContentHeightPx = 84;

bool isStandardUtilityToolbar(const std::string& name)
{
    return name == "File" || name == "Edit" || name == "Clipboard" || name == "Workbench"
        || name == "Macro" || name == "View" || name == "Individual views"
        || name == "Individual Views" || name == "Structure" || name == "Help";
}

bool isTabWorkbenchAvailable(const std::string& workbenchName, const QStringList& available)
{
    if (workbenchName.empty() || available.isEmpty()) {
        return true;
    }
    const QString wb = QString::fromStdString(workbenchName);
    if (available.contains(wb)) {
        return true;
    }
    if (workbenchName == "DrawingWorkbench" && available.contains(QStringLiteral("TechDrawWorkbench"))) {
        return true;
    }
    return false;
}

bool isDrawingWorkbenchName(const std::string& workbenchName)
{
    return workbenchName == "DrawingWorkbench" || workbenchName == "TechDrawWorkbench";
}

void lockToolBarToNaturalSize(QToolBar* bar)
{
    if (!bar) {
        return;
    }
    if (auto* layout = bar->layout()) {
        layout->setContentsMargins(0, 0, 0, 0);
        layout->setSpacing(1);
    }
    bar->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Fixed);
    bar->ensurePolished();
    if (auto* layout = bar->layout()) {
        layout->invalidate();
        layout->activate();
    }
    const QSize hint = bar->sizeHint();
    if (hint.isValid()) {
        bar->setMinimumWidth(hint.width() + 2);
    }
}

}  // namespace

CommandRibbonBar::CommandRibbonBar(QWidget* parent)
    : QWidget(parent)
{
    setObjectName(QStringLiteral("CommandRibbonBar"));
    CommandRibbonRegistry::instance().ensureDefaultsRegistered();

    setupUi();
    setupQuickAccessBar();
    connectApplicationSignals();

    auto hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/MainWindow"
    );
    setCollapsed(hGrp->GetBool("CommandRibbonCollapsed", false));
    retranslateUi();
}

CommandRibbonBar::~CommandRibbonBar() = default;

void CommandRibbonBar::setupUi()
{
    auto* rootLayout = new QVBoxLayout(this);
    rootLayout->setContentsMargins(0, 0, 0, 0);
    rootLayout->setSpacing(0);

    // Top row: Quick Access + Context Tab Strip + "+ More" Workbench Switcher + Collapse Toggle
    m_headerWidget = new QWidget(this);
    m_headerWidget->setObjectName(QStringLiteral("commandRibbonHeader"));
    auto* headerLayout = new QHBoxLayout(m_headerWidget);
    headerLayout->setContentsMargins(4, 1, 4, 0);
    headerLayout->setSpacing(4);

    m_quickAccessBar = new QToolBar(m_headerWidget);
    m_quickAccessBar->setObjectName(QStringLiteral("*commandRibbonQuickAccess"));
    m_quickAccessBar->setProperty("ribbonDensity", QStringLiteral("qat"));
    m_quickAccessBar->setMovable(false);
    m_quickAccessBar->setFloatable(false);
    m_quickAccessBar->setIconSize(QSize(kQuickAccessIconPx, kQuickAccessIconPx));
    m_quickAccessBar->setToolButtonStyle(Qt::ToolButtonIconOnly);
    headerLayout->addWidget(m_quickAccessBar);

    auto* headerDivider = new QFrame(m_headerWidget);
    headerDivider->setObjectName(QStringLiteral("commandRibbonHeaderDivider"));
    headerDivider->setFrameShape(QFrame::VLine);
    headerDivider->setFrameShadow(QFrame::Plain);
    headerLayout->addWidget(headerDivider);

    m_tabBar = new QTabBar(m_headerWidget);
    m_tabBar->setObjectName(QStringLiteral("commandRibbonTabBar"));
    m_tabBar->setExpanding(false);
    m_tabBar->setDrawBase(false);
    m_tabBar->setUsesScrollButtons(true);
    m_tabBar->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    connect(m_tabBar, &QTabBar::currentChanged, this, &CommandRibbonBar::onTabBarCurrentChanged);
    headerLayout->addWidget(m_tabBar, 1);

    m_searchButton = new QToolButton(m_headerWidget);
    m_searchButton->setObjectName(QStringLiteral("commandRibbonSearchButton"));
    m_searchButton->setAutoRaise(true);
    m_searchButton->setToolButtonStyle(Qt::ToolButtonTextOnly);
    m_searchButton->setText(QStringLiteral("⌕"));
    connect(m_searchButton, &QToolButton::clicked, this, &CommandRibbonBar::searchRequested);
    headerLayout->addWidget(m_searchButton);

    m_moreMenu = new QMenu(this);
    m_moreButton = new QToolButton(m_headerWidget);
    m_moreButton->setObjectName(QStringLiteral("commandRibbonMoreButton"));
    m_moreButton->setPopupMode(QToolButton::InstantPopup);
    m_moreButton->setToolButtonStyle(Qt::ToolButtonTextOnly);
    m_moreButton->setMenu(m_moreMenu);
    connect(m_moreMenu, &QMenu::aboutToShow, this, &CommandRibbonBar::rebuildMoreWorkbenchesMenu);
    headerLayout->addWidget(m_moreButton);

    m_collapseButton = new QToolButton(m_headerWidget);
    m_collapseButton->setObjectName(QStringLiteral("commandRibbonCollapseButton"));
    m_collapseButton->setCheckable(true);
    m_collapseButton->setAutoRaise(true);
    connect(m_collapseButton, &QToolButton::toggled, this, &CommandRibbonBar::onCollapseToggled);
    headerLayout->addWidget(m_collapseButton);

    rootLayout->addWidget(m_headerWidget);

    // Bottom row: Horizontally scrollable command strip
    m_contentScroll = new QScrollArea(this);
    m_contentScroll->setObjectName(QStringLiteral("commandRibbonScroll"));
    m_contentScroll->setFrameShape(QFrame::NoFrame);
    m_contentScroll->setWidgetResizable(true);
    m_contentScroll->setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    m_contentScroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_contentScroll->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    m_contentScroll->setFixedHeight(kRibbonContentHeightPx);

    m_stripContainer = new QWidget(m_contentScroll);
    m_stripContainer->setObjectName(QStringLiteral("commandRibbonStrip"));
    m_stripLayout = new QHBoxLayout(m_stripContainer);
    m_stripLayout->setContentsMargins(4, 2, 4, 1);
    m_stripLayout->setSpacing(4);
    m_stripLayout->addStretch(1);

    m_contentScroll->setWidget(m_stripContainer);
    m_contentScroll->hide();
    m_collapseButton->hide();
    rootLayout->addWidget(m_contentScroll);
}

void CommandRibbonBar::setupQuickAccessBar()
{
    if (!Application::Instance) {
        return;
    }
    CommandManager& cmdMgr = Application::Instance->commandManager();
    for (const char* cmdName : {"Std_New", "Std_Open", "Std_Save", "Std_Undo", "Std_Redo", "Std_Refresh"}) {
        cmdMgr.addTo(cmdName, m_quickAccessBar);
    }
    lockToolBarToNaturalSize(m_quickAccessBar);
}

void CommandRibbonBar::connectApplicationSignals()
{
    if (!Application::Instance) {
        return;
    }

    m_connInEdit = Application::Instance->signalInEdit.connect(
        [this](const ViewProviderDocumentObject& vp) {
            if (isSketchObjectType(vp)) {
                m_inSketchEdit = true;
                refreshContext(m_currentWorkbench, m_inSketchEdit, m_isDrawingView);
            }
        }
    );

    m_connResetEdit = Application::Instance->signalResetEdit.connect(
        [this](const ViewProviderDocumentObject& vp) {
            if (isSketchObjectType(vp) && m_inSketchEdit) {
                m_inSketchEdit = false;
                refreshContext(m_currentWorkbench, m_inSketchEdit, m_isDrawingView);
            }
        }
    );

    m_connRefreshWorkbenches = Application::Instance->signalRefreshWorkbenches.connect([this]() {
        rebuildMoreWorkbenchesMenu();
    });
}

bool CommandRibbonBar::isSketchObjectType(const ViewProviderDocumentObject& vp)
{
    const App::DocumentObject* obj = vp.getObject();
    if (!obj) {
        return false;
    }
    const Base::Type sketchType = Base::Type::fromName("Sketcher::SketchObject");
    return !sketchType.isBad() && obj->isDerivedFrom(sketchType);
}

bool CommandRibbonBar::isDrawingMdiView(const MDIView* view)
{
    if (!view) {
        return false;
    }
    const Base::Type drawingPageViewType = Base::Type::fromName("TechDrawGui::MDIViewPage");
    return !drawingPageViewType.isBad() && view->isDerivedFrom(drawingPageViewType);
}

bool CommandRibbonBar::isStartMdiView(const MDIView* view)
{
    if (!view) {
        return false;
    }
    const Base::Type startViewType = Base::Type::fromName("StartGui::StartView");
    return !startViewType.isBad() && view->isDerivedFrom(startViewType);
}

void CommandRibbonBar::onWorkbenchActivated(const QString& workbenchName)
{
    refreshContext(workbenchName.toStdString(), m_inSketchEdit, m_isDrawingView);
}

void CommandRibbonBar::onWindowActivated(MDIView* view)
{
    const bool drawingNow = isDrawingMdiView(view);
    const bool startNow = isStartMdiView(view);
    if (drawingNow != m_isDrawingView || startNow != m_isStartView) {
        m_isDrawingView = drawingNow;
        m_isStartView = startNow;
        refreshContext(m_currentWorkbench, m_inSketchEdit, m_isDrawingView);
    }
}

void CommandRibbonBar::setFallbackToolBarItems(
    const ToolBarItem* rootItems,
    const std::string& workbenchName
)
{
    m_fallbackGroups.clear();
    m_fallbackWorkbench = workbenchName;
    if (!rootItems) {
        return;
    }

    const QList<ToolBarItem*> toolbars = rootItems->getItems();
    for (ToolBarItem* tbItem : toolbars) {
        if (!tbItem || isStandardUtilityToolbar(tbItem->command())) {
            continue;
        }
        RibbonGroupDef group;
        group.id = "wb_tb_" + tbItem->command();
        group.title = tbItem->command();
        for (ToolBarItem* cmdItem : tbItem->getItems()) {
            if (!cmdItem || cmdItem->command() == "Separator") {
                continue;
            }
            group.commands.push_back(RibbonCommandEntry {
                .commandName = cmdItem->command(),
                .size = RibbonButtonSize::Large,
                .label = {},
            });
        }
        if (!group.commands.empty()) {
            m_fallbackGroups.push_back(std::move(group));
        }
    }

    if (!CommandRibbonRegistry::instance().hasContext(workbenchName) && !m_isDrawingView) {
        refreshContext(workbenchName, m_inSketchEdit, m_isDrawingView);
    }
}

std::vector<RibbonGroupDef> CommandRibbonBar::buildFallbackGroupsFromToolBars() const
{
    if (m_fallbackWorkbench == m_currentWorkbench && !m_fallbackGroups.empty()) {
        return m_fallbackGroups;
    }
    return {};
}

void CommandRibbonBar::refreshContext(
    const std::string& workbenchName,
    bool inSketchEdit,
    bool isDrawingView
)
{
    const bool sameContext = (workbenchName == m_currentWorkbench && inSketchEdit == m_inSketchEdit
                              && isDrawingView == m_isDrawingView);
    const std::string prevActiveTabId = activeTabId();

    m_currentWorkbench = workbenchName;
    m_inSketchEdit = inSketchEdit;
    m_isDrawingView = isDrawingView;

    auto& registry = CommandRibbonRegistry::instance();
    registry.ensureDefaultsRegistered();

    m_visibleTabs = registry.resolveTabsForContext(workbenchName, inSketchEdit, isDrawingView);
    std::string targetTabId = registry.resolveActiveTabId(workbenchName, inSketchEdit, isDrawingView);
    if (sameContext && !prevActiveTabId.empty()) {
        const bool stillVisible = std::any_of(
            m_visibleTabs.begin(),
            m_visibleTabs.end(),
            [&prevActiveTabId](const RibbonTabDef& t) { return t.id == prevActiveTabId; }
        );
        if (stillVisible) {
            targetTabId = prevActiveTabId;
        }
    }

    // For other workbenches chosen from "+ More" (CAM, BIM, Draft, Part, Mesh, Addons),
    // keep the adapted CAD tabs visible and show the active workbench as a temporary tab
    // right before Evaluate so users can return to Part/Assembly/FEM/Drawing in one click.
    if (!registry.hasContext(workbenchName) && !isDrawingView && !workbenchName.empty()
        && workbenchName != "NoneWorkbench") {
        RibbonTabDef fallbackTab;
        fallbackTab.id = "fallback_" + workbenchName;
        fallbackTab.workbenchName = workbenchName;
        if (Application::Instance) {
            QString menuText = Application::Instance->workbenchMenuText(
                QString::fromStdString(workbenchName)
            );
            fallbackTab.title = !menuText.isEmpty() ? menuText.toStdString() : workbenchName;
        }
        else {
            fallbackTab.title = workbenchName;
        }
        fallbackTab.groups = buildFallbackGroupsFromToolBars();

        m_visibleTabs.clear();
        for (const auto& tabId : registry.primary3DTabIds()) {
            if (tabId == "evaluate_tools") {
                continue;
            }
            if (const auto* tab = registry.findTab(tabId)) {
                m_visibleTabs.push_back(*tab);
            }
        }
        const std::string fallbackTabId = fallbackTab.id;
        m_visibleTabs.push_back(std::move(fallbackTab));
        if (const auto* evalTab = registry.findTab("evaluate_tools")) {
            m_visibleTabs.push_back(*evalTab);
        }
        if (targetTabId.empty()) {
            targetTabId = fallbackTabId;
        }
    }

    // Auto-show contextual Tensile tab whenever the active document holds a Tensile study,
    // even while working in Features/Assembly/FEM, while keeping default CAD documents clean.
    if (!isDrawingView && !m_isStartView) {
        const App::Document* activeDoc = App::GetApplication().getActiveDocument();
        bool hasStretchStudy = false;
        bool hasMembraneStudy = false;
        bool hasGeodesicStudy = false;
        if (activeDoc) {
            for (const App::DocumentObject* obj : activeDoc->getObjects()) {
                if (!obj) {
                    continue;
                }
                if (obj->getPropertyByName("GeodesicDomeConfigJSON")) {
                    hasGeodesicStudy = true;
                    continue;
                }
                if (const auto* studyProp = dynamic_cast<const App::PropertyString*>(
                        obj->getPropertyByName("TensileStudyType"))) {
                    const std::string stype = studyProp->getValue();
                    if (stype.rfind("geodesic_dome_", 0) == 0) {
                        hasGeodesicStudy = true;
                        continue;
                    }
                    if (stype.rfind("stretch_", 0) == 0) {
                        hasStretchStudy = true;
                        continue;
                    }
                    if (!stype.empty()) {
                        hasMembraneStudy = true;
                        continue;
                    }
                }
                if (obj->getPropertyByName("StretchConfigJSON")) {
                    hasStretchStudy = true;
                }
            }
        }
        auto ensureContextualTab = [&](const char* tabId) {
            const bool alreadyShown = std::any_of(
                m_visibleTabs.begin(),
                m_visibleTabs.end(),
                [tabId](const RibbonTabDef& t) { return t.id == tabId; }
            );
            if (!alreadyShown) {
                if (const auto* tabDef = registry.findTab(tabId)) {
                    auto evalIt = std::find_if(
                        m_visibleTabs.begin(),
                        m_visibleTabs.end(),
                        [](const RibbonTabDef& t) { return t.id == "evaluate_tools"; }
                    );
                    m_visibleTabs.insert(evalIt, *tabDef);
                }
            }
        };
        if (hasGeodesicStudy) {
            ensureContextualTab("geodesic_dome_design");
        }
        if (hasStretchStudy) {
            ensureContextualTab("stretch_tent_design");
        }
        if (hasMembraneStudy) {
            ensureContextualTab("tensile_design");
        }
    }

    // Filter out tabs whose owning workbench is not installed/built in this session.
    if (Application::Instance) {
        const QStringList available = Application::Instance->workbenches();
        if (!available.isEmpty()) {
            std::erase_if(m_visibleTabs, [&available](const RibbonTabDef& tab) {
                return !isTabWorkbenchAvailable(tab.workbenchName, available);
            });
        }
    }

    m_updatingTabs = true;
    {
        const QSignalBlocker blocker(m_tabBar);
        while (m_tabBar->count() > 0) {
            m_tabBar->removeTab(0);
        }

        int targetIndex = 0;
        for (std::size_t i = 0; i < m_visibleTabs.size(); ++i) {
            const auto& tab = m_visibleTabs[i];
            QString label = QCoreApplication::translate("CommandRibbon", tab.title.c_str());
            label.replace(QLatin1Char('&'), QStringLiteral("&&"));
            const int idx = m_tabBar->addTab(label);
            m_tabBar->setTabData(idx, QString::fromStdString(tab.id));
            if (tab.id == targetTabId) {
                targetIndex = idx;
            }
        }

        if (m_tabBar->count() > 0) {
            m_tabBar->setCurrentIndex(targetIndex);
        }
    }
    m_updatingTabs = false;

    buildActiveTabContent();
}

bool CommandRibbonBar::selectTabById(const std::string& tabId)
{
    for (int i = 0; i < m_tabBar->count(); ++i) {
        if (m_tabBar->tabData(i).toString().toStdString() == tabId) {
            m_tabBar->setCurrentIndex(i);
            return true;
        }
    }
    return false;
}

void CommandRibbonBar::setCollapsed(bool collapsed)
{
    const bool wantVisible = !collapsed && !m_visibleTabs.empty() && !m_isStartView;
    if (m_collapsed == collapsed && m_contentScroll->isVisible() == wantVisible) {
        return;
    }
    m_collapsed = collapsed;
    m_contentScroll->setVisible(wantVisible);
    {
        const QSignalBlocker blocker(m_collapseButton);
        m_collapseButton->setChecked(m_collapsed);
    }
    m_collapseButton->setText(m_collapsed ? QStringLiteral("▾") : QStringLiteral("▴"));
    m_collapseButton->setToolTip(
        m_collapsed ? tr("Expand Command Ribbon") : tr("Collapse Command Ribbon")
    );
    Q_EMIT collapsedChanged(m_collapsed);
}

bool CommandRibbonBar::isCollapsed() const
{
    return m_collapsed;
}

std::vector<std::string> CommandRibbonBar::visibleTabIds() const
{
    std::vector<std::string> ids;
    ids.reserve(m_visibleTabs.size());
    for (const auto& tab : m_visibleTabs) {
        ids.push_back(tab.id);
    }
    return ids;
}

std::string CommandRibbonBar::activeTabId() const
{
    const int idx = m_tabBar->currentIndex();
    if (idx < 0 || idx >= m_tabBar->count()) {
        return {};
    }
    return m_tabBar->tabData(idx).toString().toStdString();
}

void CommandRibbonBar::onTabBarCurrentChanged(int index)
{
    if (m_updatingTabs || index < 0 || static_cast<std::size_t>(index) >= m_visibleTabs.size()) {
        return;
    }

    const RibbonTabDef selectedTab = m_visibleTabs[static_cast<std::size_t>(index)];

    // Lazy-activate the owning workbench when clicking a cross-workbench tab
    // (e.g., clicking "Assembly", "FEM", or "Drawing" while in PartDesign).
    if (Application::Instance && !selectedTab.workbenchName.empty()) {
        const QStringList available = Application::Instance->workbenches();
        std::string targetWbName = selectedTab.workbenchName;
        if (targetWbName == "DrawingWorkbench"
            && !available.contains(QStringLiteral("DrawingWorkbench"))
            && available.contains(QStringLiteral("TechDrawWorkbench"))) {
            targetWbName = "TechDrawWorkbench";
        }

        const bool switchOutOfDrawing = m_isDrawingView && !isDrawingWorkbenchName(targetWbName);
        if (switchOutOfDrawing) {
            m_isDrawingView = false;
            if (Gui::Document* guiDoc = Application::Instance->activeDocument()) {
                const auto views3d = guiDoc->getMDIViewsOfType(View3DInventor::getClassTypeId());
                if (!views3d.empty() && getMainWindow()) {
                    getMainWindow()->setActiveWindow(views3d.front());
                }
            }
        }

        const QString targetWb = QString::fromStdString(targetWbName);
        if (available.contains(targetWb)
            && (targetWbName != m_currentWorkbench || switchOutOfDrawing)) {
            Application::Instance->activateWorkbench(targetWbName.c_str());
            selectTabById(selectedTab.id);
        }
    }

    buildActiveTabContent();
    Q_EMIT tabActivated(QString::fromStdString(activeTabId()));
}

void CommandRibbonBar::onCollapseToggled(bool checked)
{
    setCollapsed(checked);
    auto hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/MainWindow"
    );
    hGrp->SetBool("CommandRibbonCollapsed", checked);
}

void CommandRibbonBar::clearStripLayout()
{
    while (QLayoutItem* item = m_stripLayout->takeAt(0)) {
        if (QWidget* widget = item->widget()) {
            widget->hide();
            widget->setParent(nullptr);
            widget->deleteLater();
        }
        delete item;
    }
}

void CommandRibbonBar::buildActiveTabContent()
{
    clearStripLayout();

    const bool hasTabs = !m_visibleTabs.empty();
    const bool showStrip = hasTabs && !m_collapsed && !m_isStartView;
    m_collapseButton->setVisible(hasTabs && !m_isStartView);
    m_contentScroll->setVisible(showStrip);

    const int idx = m_tabBar->currentIndex();
    if (!showStrip || idx < 0 || static_cast<std::size_t>(idx) >= m_visibleTabs.size()) {
        m_stripLayout->addStretch(1);
        return;
    }

    const auto& tab = m_visibleTabs[static_cast<std::size_t>(idx)];
    bool addedAnyGroup = false;

    for (const auto& group : tab.groups) {
        QWidget* groupWidget = createGroupWidget(group);
        if (!groupWidget) {
            continue;
        }
        if (addedAnyGroup) {
            auto* sep = new QFrame(m_stripContainer);
            sep->setObjectName(QStringLiteral("commandRibbonSeparator"));
            sep->setFrameShape(QFrame::VLine);
            sep->setFrameShadow(QFrame::Plain);
            m_stripLayout->addWidget(sep);
        }
        m_stripLayout->addWidget(groupWidget);
        addedAnyGroup = true;
    }

    m_stripLayout->addStretch(1);
}

QWidget* CommandRibbonBar::createGroupWidget(const RibbonGroupDef& group)
{
    if (!Application::Instance) {
        return nullptr;
    }

    CommandManager& cmdMgr = Application::Instance->commandManager();

    auto* frame = new QFrame(m_stripContainer);
    frame->setObjectName(QStringLiteral("commandRibbonGroup"));
    frame->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Preferred);
    auto* outerLayout = new QVBoxLayout(frame);
    outerLayout->setContentsMargins(3, 0, 3, 1);
    outerLayout->setSpacing(0);

    auto* controlsRow = new QHBoxLayout();
    controlsRow->setContentsMargins(0, 0, 0, 0);
    controlsRow->setSpacing(1);

    QToolBar* largeBar = nullptr;
    std::vector<RibbonCommandEntry> compactBatch;
    int addedCommands = 0;

    auto applyLabelOverride = [](QToolBar* bar, int prevActionCount, const RibbonCommandEntry& entry) {
        if (entry.label.empty() || !bar) {
            return;
        }
        const QList<QAction*> acts = bar->actions();
        if (acts.size() > prevActionCount && acts.last()) {
            acts.last()->setIconText(QCoreApplication::translate("CommandRibbon", entry.label.c_str()));
        }
    };

    auto finishLargeBar = [&]() {
        if (largeBar) {
            lockToolBarToNaturalSize(largeBar);
            largeBar = nullptr;
        }
    };

    auto flushCompactColumn = [&]() {
        if (compactBatch.empty()) {
            return;
        }
        auto* colWidget = new QWidget(frame);
        colWidget->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Preferred);
        auto* colLayout = new QVBoxLayout(colWidget);
        colLayout->setContentsMargins(0, 0, 0, 0);
        colLayout->setSpacing(0);

        int maxRowWidth = 0;
        for (const auto& entry : compactBatch) {
            auto* rowBar = new QToolBar(colWidget);
            rowBar->setObjectName(QStringLiteral("*ribbonCompactRow"));
            rowBar->setProperty("ribbonDensity", QStringLiteral("compact"));
            rowBar->setMovable(false);
            rowBar->setFloatable(false);
            rowBar->setIconSize(QSize(kCompactRibbonIconPx, kCompactRibbonIconPx));
            rowBar->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
            const int prevCount = rowBar->actions().size();
            if (cmdMgr.addTo(entry.commandName.c_str(), rowBar)) {
                applyLabelOverride(rowBar, prevCount, entry);
                lockToolBarToNaturalSize(rowBar);
                maxRowWidth = std::max(maxRowWidth, rowBar->minimumWidth());
                colLayout->addWidget(rowBar);
                ++addedCommands;
            }
            else {
                rowBar->deleteLater();
            }
        }
        if (maxRowWidth > 0) {
            colWidget->setMinimumWidth(maxRowWidth);
        }
        colLayout->addStretch(1);
        controlsRow->addWidget(colWidget);
        compactBatch.clear();
    };

    for (const auto& entry : group.commands) {
        if (!cmdMgr.getCommandByName(entry.commandName.c_str())) {
            continue;
        }
        if (entry.size == RibbonButtonSize::Large) {
            flushCompactColumn();
            if (!largeBar) {
                largeBar = new QToolBar(frame);
                largeBar->setObjectName(QStringLiteral("*ribbonLargeBar"));
                largeBar->setProperty("ribbonDensity", QStringLiteral("large"));
                largeBar->setMovable(false);
                largeBar->setFloatable(false);
                largeBar->setIconSize(QSize(kLargeRibbonIconPx, kLargeRibbonIconPx));
                largeBar->setToolButtonStyle(Qt::ToolButtonTextUnderIcon);
                controlsRow->addWidget(largeBar);
            }
            const int prevCount = largeBar->actions().size();
            if (cmdMgr.addTo(entry.commandName.c_str(), largeBar)) {
                applyLabelOverride(largeBar, prevCount, entry);
                ++addedCommands;
            }
        }
        else {
            finishLargeBar();
            compactBatch.push_back(entry);
            if (static_cast<int>(compactBatch.size()) >= kCompactRowsPerColumn) {
                flushCompactColumn();
            }
        }
    }
    finishLargeBar();
    flushCompactColumn();

    if (addedCommands == 0) {
        frame->deleteLater();
        return nullptr;
    }

    outerLayout->addLayout(controlsRow, 1);

    auto* titleLabel = new QLabel(
        QCoreApplication::translate("CommandRibbon", group.title.c_str()),
        frame
    );
    titleLabel->setObjectName(QStringLiteral("commandRibbonGroupTitle"));
    titleLabel->setAlignment(Qt::AlignCenter);
    outerLayout->addWidget(titleLabel, 0);

    return frame;
}

void CommandRibbonBar::rebuildMoreWorkbenchesMenu()
{
    m_moreMenu->clear();
    if (!Application::Instance) {
        return;
    }

    const auto& registry = CommandRibbonRegistry::instance();
    const QStringList workbenches = Application::Instance->workbenches();
    const bool hasModernDrawing = workbenches.contains(QStringLiteral("DrawingWorkbench"));

    std::vector<std::pair<QString, QString>> otherWorkbenches;
    otherWorkbenches.reserve(static_cast<std::size_t>(workbenches.size()));

    for (const QString& wbName : workbenches) {
        const std::string wbStd = wbName.toStdString();
        if (wbStd == "NoneWorkbench" || registry.isAdaptedWorkbench(wbStd)) {
            continue;
        }
        if (!hasModernDrawing && wbStd == "TechDrawWorkbench") {
            continue;
        }
        QString label = Application::Instance->workbenchMenuText(wbName);
        if (label.isEmpty()) {
            label = wbName;
        }
        otherWorkbenches.emplace_back(label, wbName);
    }

    std::sort(
        otherWorkbenches.begin(),
        otherWorkbenches.end(),
        [](const auto& lhs, const auto& rhs) {
            return QString::compare(lhs.first, rhs.first, Qt::CaseInsensitive) < 0;
        }
    );

    for (const auto& [label, wbName] : otherWorkbenches) {
        QAction* act = m_moreMenu->addAction(QIcon(Application::Instance->workbenchIcon(wbName)), label);
        act->setData(wbName);
        act->setCheckable(true);
        act->setChecked(wbName.toStdString() == m_currentWorkbench);
        connect(act, &QAction::triggered, this, [wbName]() {
            if (Application::Instance) {
                Application::Instance->activateWorkbench(wbName.toLatin1().constData());
            }
        });
    }

    if (!otherWorkbenches.empty()) {
        m_moreMenu->addSeparator();
    }
    QAction* prefsAct = m_moreMenu->addAction(tr("Workbench Preferences..."));
    connect(prefsAct, &QAction::triggered, this, []() {
        Gui::Dialog::DlgPreferencesImp dlg(getMainWindow());
        dlg.activateGroupPage(QStringLiteral("Workbenches"), 0);
        dlg.exec();
    });
}

QMenu* CommandRibbonBar::moreWorkbenchesMenu() const
{
    return m_moreMenu;
}

QToolButton* CommandRibbonBar::searchButton() const
{
    return m_searchButton;
}

void CommandRibbonBar::retranslateUi()
{
    if (m_searchButton) {
        m_searchButton->setToolTip(tr("Search Commands (Alt+C / Ctrl+K)"));
    }
    m_moreButton->setText(tr("+ More"));
    m_moreButton->setToolTip(tr("Other workbenches (not pinned in the ribbon)"));
    m_collapseButton->setText(m_collapsed ? QStringLiteral("▾") : QStringLiteral("▴"));
    m_collapseButton->setToolTip(
        m_collapsed ? tr("Expand Command Ribbon") : tr("Collapse Command Ribbon")
    );

    // Retranslate tab labels and group titles
    if (!m_visibleTabs.empty()) {
        const QSignalBlocker blocker(m_tabBar);
        for (int i = 0; i < m_tabBar->count() && static_cast<std::size_t>(i) < m_visibleTabs.size();
             ++i) {
            m_tabBar->setTabText(
                i,
                QCoreApplication::translate(
                    "CommandRibbon",
                    m_visibleTabs[static_cast<std::size_t>(i)].title.c_str()
                )
            );
        }
        buildActiveTabContent();
    }
}

void CommandRibbonBar::scheduleStyleRelayout()
{
    if (m_relayoutScheduled) {
        return;
    }
    m_relayoutScheduled = true;
    QTimer::singleShot(0, this, [this]() {
        m_relayoutScheduled = false;
        if (m_quickAccessBar) {
            m_quickAccessBar->setMinimumWidth(0);
            lockToolBarToNaturalSize(m_quickAccessBar);
        }
        if (!m_visibleTabs.empty() && !m_isStartView) {
            buildActiveTabContent();
        }
    });
}

void CommandRibbonBar::changeEvent(QEvent* event)
{
    if (event) {
        if (event->type() == QEvent::LanguageChange) {
            retranslateUi();
        }
        else if (event->type() == QEvent::StyleChange || event->type() == QEvent::FontChange) {
            scheduleStyleRelayout();
        }
    }
    QWidget::changeEvent(event);
}

}  // namespace Gui
