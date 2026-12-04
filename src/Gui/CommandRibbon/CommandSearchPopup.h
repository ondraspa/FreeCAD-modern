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
#include <QIcon>
#include <QPoint>
#include <QString>

#include <FCGlobal.h>

class QLabel;
class QLineEdit;
class QListWidget;
class QListWidgetItem;

namespace Gui
{

/**
 * Lightweight searchable command descriptor used by CommandSearchPopup and unit tests.
 */
struct GuiExport CommandSearchEntry
{
    std::string commandName;
    QString title;
    QString group;
    QString toolTip;
    QString shortcut;
    QIcon icon;
    bool isActive {true};
};

/**
 * Onshape (Alt+C) / SolidWorks-style floating fuzzy Command Search palette.
 *
 * Allows launching any registered command in 2-3 keystrokes with CAD synonym aliases
 * (e.g. "extrude" -> PartDesign_Pad, "cut" -> PartDesign_Pocket, "select other" -> Std_ClarifySelection).
 */
class GuiExport CommandSearchPopup: public QFrame
{
    Q_OBJECT

public:
    explicit CommandSearchPopup(QWidget* parent = nullptr);
    ~CommandSearchPopup() override = default;

    /// Open the popup anchored below anchorGlobalPos (or centered on parent if null).
    void openAt(const QPoint& anchorGlobalPos = QPoint());

    /// Populate entries from a custom list (primarily for unit tests).
    void setEntriesForTesting(std::vector<CommandSearchEntry> entries);

    /// Pure fuzzy + CAD-alias scoring helper (returns > 0 on match, higher is better).
    static int scoreEntry(const CommandSearchEntry& entry, const QString& query);

    /// Filter and rank entries for query, prioritizing active commands and stronger matches.
    static std::vector<CommandSearchEntry> rankEntries(
        const std::vector<CommandSearchEntry>& entries,
        const QString& query,
        std::size_t maxResults = 14
    );

    /// Return currently displayed command names in ranked order (for testing/introspection).
    std::vector<std::string> visibleCommandNames() const;

    /// Set query text programmatically (for testing).
    void setQueryText(const QString& text);

    /// Trigger the currently highlighted result (returns executed command name or empty).
    std::string triggerCurrentSelection();

    void dismiss();

Q_SIGNALS:
    void commandExecuted(const QString& commandName);
    void dismissed();

protected:
    bool eventFilter(QObject* watched, QEvent* event) override;
    void hideEvent(QHideEvent* event) override;

private Q_SLOTS:
    void onQueryChanged(const QString& text);
    void onItemActivated(QListWidgetItem* item);

private:
    void collectRegisteredCommands();
    void rebuildResults(const QString& query);
    static QString stripMnemonic(const QString& text);

    QLineEdit* m_searchEdit {nullptr};
    QListWidget* m_resultsList {nullptr};
    QLabel* m_hintLabel {nullptr};

    std::vector<CommandSearchEntry> m_allEntries;
    std::vector<CommandSearchEntry> m_filteredEntries;
    bool m_usingCustomEntries {false};
};

}  // namespace Gui
