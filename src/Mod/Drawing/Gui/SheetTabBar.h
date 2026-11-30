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

#pragma once

#include <QFrame>
#include <QPointer>
#include <fastsignals/signal.h>

#include <Mod/Drawing/DrawingGlobal.h>

class QLabel;
class QTabBar;
class QToolButton;

namespace Gui
{
class MDIView;
}

namespace TechDraw
{
class DrawPage;
}

namespace TechDrawGui
{
class MDIViewPage;
}

namespace DrawingGui
{

/**
 * SolidWorks-inspired bottom Sheet Tab Strip (Sheet1 | Sheet2 | +) attached to
 * active TechDraw MDIViewPage windows for 1-click sheet switching, adding,
 * renaming, and sheet-scale visibility.
 */
class DrawingGuiExport SheetTabBar: public QFrame
{
    Q_OBJECT

public:
    explicit SheetTabBar(TechDrawGui::MDIViewPage* pageView, QWidget* parent = nullptr);
    ~SheetTabBar() override;

    static SheetTabBar* ensureInstalled(Gui::MDIView* view);

    void rebuildTabs();

private:
    void scheduleRebuild();
    void onTabClicked(int index);
    void onAddSheetClicked();
    void onContextMenuRequested(const QPoint& pos);
    TechDraw::DrawPage* pageAtTab(int index) const;

    QPointer<TechDrawGui::MDIViewPage> m_pageView;
    QTabBar* m_tabBar {nullptr};
    QToolButton* m_addButton {nullptr};
    QLabel* m_scaleLabel {nullptr};
    bool m_rebuildScheduled {false};
    bool m_updatingTabs {false};

    fastsignals::scoped_connection m_connNewObj;
    fastsignals::scoped_connection m_connDelObj;
    fastsignals::scoped_connection m_connRelabelObj;
    fastsignals::scoped_connection m_connChangedObj;
};

}  // namespace DrawingGui
