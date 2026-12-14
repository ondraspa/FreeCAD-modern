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
#include <QList>
#include <QPoint>
#include <QString>

#include <FCGlobal.h>
#include <Gui/CommandRibbon/CommandSearchPopup.h>

class QAction;
class QLabel;
class QLineEdit;
class QListWidget;
class QListWidgetItem;
class QVBoxLayout;

namespace Gui
{

/**
 * Modern S-Key Context-Aware Cursor Shortcut Palette spawned at the cursor.
 *
 * Renders a compact multi-row icon grid of context-relevant commands (Part, Sketch,
 * Assembly, Drawing, FEM/CFD/TopOpt, Tensile/Stretch) plus an inline fuzzy command
 * search bar reusing CAD synonym ranking. Dismisses immediately on invocation,
 * Escape, or clicking outside.
 */
class GuiExport ShortcutBarPopup: public QFrame
{
    Q_OBJECT

public:
    explicit ShortcutBarPopup(QWidget* parent = nullptr);
    ~ShortcutBarPopup() override = default;

    bool showForContext(
        const QString& contextLabel,
        const std::vector<std::string>& commands,
        const QPoint& globalPos
    );

    bool showForActions(
        const QString& contextLabel,
        const QList<QAction*>& actions,
        const QPoint& globalPos
    );

    int actionCount() const;
    QString headerText() const;

    /// Programmatically set the inline search query (useful for tests and scripting).
    void setSearchQuery(const QString& query);

    /// Return currently visible fuzzy search match labels/command IDs.
    std::vector<std::string> visibleSearchCommands() const;

    /// Invoke the currently highlighted inline search result (returns command name or empty).
    std::string triggerCurrentSearchMatch();

protected:
    void keyPressEvent(QKeyEvent* event) override;
    bool eventFilter(QObject* watched, QEvent* event) override;

private Q_SLOTS:
    void onSearchTextChanged(const QString& text);
    void onSearchItemActivated(QListWidgetItem* item);

private:
    void clearRows();
    void collectSearchEntries();
    void rebuildSearchResults(const QString& query);
    void positionAt(const QPoint& globalPos);

    QLabel* m_headerLabel {nullptr};
    QLabel* m_keyBadge {nullptr};
    QVBoxLayout* m_rowsLayout {nullptr};
    QLineEdit* m_searchEdit {nullptr};
    QListWidget* m_resultsList {nullptr};
    QPoint m_anchorPos;
    int m_actionCount {0};
    bool m_usingRawActions {false};
    QList<QAction*> m_rawActions;
    std::vector<CommandSearchEntry> m_searchEntries;
};

}  // namespace Gui
