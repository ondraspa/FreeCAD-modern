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
#include <QRect>

#include <FCGlobal.h>

class QLabel;
class QToolButton;

namespace Gui
{

/**
 * SolidWorks-style floating Isolate banner hosted at the top-center of the active 3D view.
 *
 * Lets the user toggle context parts between Hidden and Transparent while isolating
 * selected objects, and cleanly exit Isolate to restore all original visibilities.
 */
class GuiExport IsolateOverlayBar: public QFrame
{
    Q_OBJECT

public:
    enum class ContextMode
    {
        Hidden,
        Transparent
    };

    explicit IsolateOverlayBar(QWidget* parent = nullptr);
    ~IsolateOverlayBar() override = default;

    void showIsolating(int isolatedCount, ContextMode mode = ContextMode::Hidden);
    void dismiss();

    ContextMode contextMode() const;
    int isolatedCount() const;

    void updateGeometryInRect(const QRect& hostRect, int topOffsetPx = 44);

Q_SIGNALS:
    void contextModeChanged(Gui::IsolateOverlayBar::ContextMode mode);
    void exitRequested();

private:
    void setModeUi(ContextMode mode);

    QLabel* m_statusLabel {nullptr};
    QToolButton* m_hiddenBtn {nullptr};
    QToolButton* m_transparentBtn {nullptr};
    QToolButton* m_exitBtn {nullptr};

    ContextMode m_mode {ContextMode::Hidden};
    int m_isolatedCount {0};
};

}  // namespace Gui
