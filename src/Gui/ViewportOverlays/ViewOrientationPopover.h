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

#include <string>
#include <vector>

#include <QFrame>
#include <QPoint>
#include <QString>

#include <FCGlobal.h>

class QGridLayout;
class QHBoxLayout;
class QToolButton;

namespace Gui
{

/**
 * Floating View Orientation popover triggered by Shift+Space (preserving Space
 * for FreeCAD's standard Hide/Show toggle).
 *
 * Displays a compact 3x3 orthographic & axonometric orientation grid (Top,
 * Isometric, Dimetric, Left, Front, Right, Bottom, Rear, Trimetric) plus a
 * bottom quick-action bar (Normal To, Fit All, Section Cut) directly at the
 * cursor, dismissing on invocation, Escape, or clicking outside.
 */
class GuiExport ViewOrientationPopover: public QFrame
{
    Q_OBJECT

public:
    struct ViewEntry
    {
        QString label;
        std::string commandName;
        QString fallbackIconName;
        QString shortcutHint;
    };

    explicit ViewOrientationPopover(QWidget* parent = nullptr);
    ~ViewOrientationPopover() override = default;

    void showAt(const QPoint& globalPos);
    void dismiss();

    static std::vector<ViewEntry> defaultOrientationEntries();
    static std::vector<ViewEntry> defaultQuickActionEntries();

    int orientationButtonCount() const;
    int quickActionButtonCount() const;

Q_SIGNALS:
    void commandTriggered(const QString& commandName);

protected:
    void keyPressEvent(QKeyEvent* event) override;

private:
    QToolButton* createViewButton(const ViewEntry& entry, bool compactAction);
    void invokeCommand(const std::string& commandName);
    void positionAt(const QPoint& globalPos);

    QGridLayout* m_gridLayout {nullptr};
    QHBoxLayout* m_quickBarLayout {nullptr};
    int m_orientationCount {0};
    int m_quickActionCount {0};
};

}  // namespace Gui
