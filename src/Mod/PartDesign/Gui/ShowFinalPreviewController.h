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

#include <optional>

#include <QObject>
#include <QPointer>

#include <fastsignals/signal.h>

#include <Gui/ViewProvider.h>
#include <Mod/PartDesign/PartDesignGlobal.h>

#include "Instant3DHelper.h"

class QToolButton;
class SoSeparator;

namespace Gui
{
class Document;
class View3DInventorViewer;
class ViewProviderDocumentObject;
}  // namespace Gui

namespace PartDesignGui
{

/**
 * Manages the translucent "Show Final" ghost preview while editing an earlier (mid-tree) feature
 * or sketch inside a PartDesign::Body.
 *
 * Captures a static snapshot of the Body's Tip shape at edit entry (preventing cyclic recomputes),
 * presents a compact "Show Final" toggle pill beneath the viewport Confirmation Corner, and
 * cleanly detaches the unpickable translucent ghost when toggled off or when editing ends.
 */
class PartDesignGuiExport ShowFinalPreviewController: public QObject
{
    Q_OBJECT

public:
    static void init();
    static void shutdown();
    static ShowFinalPreviewController* instance();

    bool isMidTreeEditActive() const;
    bool isGhostVisible() const;
    void setGhostVisible(bool visible);
    void toggleGhost();

    QToolButton* toggleButton() const;
    void clearSession();

protected:
    bool eventFilter(QObject* watched, QEvent* event) override;

private:
    explicit ShowFinalPreviewController(QObject* parent = nullptr);
    ~ShowFinalPreviewController() override;

    void onEditStarted(const Gui::ViewProviderDocumentObject& vp);
    void onEditEnded();
    void attachGhost();
    void detachGhost();
    void ensureToggleButton(Gui::View3DInventorViewer* viewer);
    void destroyToggleButton();
    void positionToggleButton();

    std::optional<ShowFinalSnapshot> m_snapshot;
    QPointer<Gui::View3DInventorViewer> m_viewer;
    QPointer<QToolButton> m_toggleButton;
    Gui::CoinPtr<SoSeparator> m_ghostRoot;
    bool m_ghostVisible {false};

    fastsignals::scoped_connection m_connInEdit;
    fastsignals::scoped_connection m_connResetEdit;
    fastsignals::scoped_connection m_connDeleteDoc;
};

}  // namespace PartDesignGui
