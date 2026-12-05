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

#include <vector>

#include <QFrame>
#include <QString>
#include <fastsignals/connection.h>

#include <FCGlobal.h>

class QComboBox;
class QLabel;
class QLineEdit;
class QTableWidget;
class QTableWidgetItem;
class QToolButton;
class QWidget;

namespace App
{
class Document;
class DocumentObject;
class Property;
class VarSet;
}  // namespace App

namespace Gui
{

/**
 * Compact collapsible Variables drawer embedded in the left Model tree pane.
 *
 * Backed directly by native App::VarSet objects so all documents remain 100%
 * compatible with upstream FreeCAD .FCStd files. Supports instant inline
 * variable creation, inline value editing with live recompute, and removal,
 * paired with `#name` autocomplete in ExpressionCompleter.
 */
class GuiExport QuickVariablePanel: public QFrame
{
    Q_OBJECT

public:
    enum class VariableKind
    {
        Length,
        Angle,
        Float,
        Integer,
        String
    };

    struct VariableEntry
    {
        App::VarSet* varSet {nullptr};
        QString varSetName;
        QString name;
        QString displayValue;
        QString expressionRef;
        QString typeLabel;
    };

    explicit QuickVariablePanel(QWidget* parent = nullptr);
    ~QuickVariablePanel() override = default;

    bool isExpanded() const;
    void setExpanded(bool expanded);

    int variableCount() const;
    void refreshNow();

    /// Pure document-level helpers (callable headlessly and from unit tests).
    static bool isValidVariableName(const QString& name);
    static App::VarSet* findOrCreateVarSet(App::Document* doc);
    static std::vector<VariableEntry> collectVariables(App::Document* doc);
    static bool addVariable(
        App::Document* doc,
        const QString& name,
        const QString& valueText,
        VariableKind kind,
        QString* errorOut = nullptr
    );
    static bool updateVariableValue(
        App::VarSet* varSet,
        const QString& name,
        const QString& valueText,
        QString* errorOut = nullptr
    );
    static bool removeVariable(App::VarSet* varSet, const QString& name);
    static QString formatPropertyValue(const App::Property* prop);

Q_SIGNALS:
    void variablesChanged();

private Q_SLOTS:
    void onToggleExpanded();
    void onQuickAddClicked();
    void onCommitAddVariable();
    void onTableItemChanged(QTableWidgetItem* item);

private:
    void scheduleRefresh();
    void connectApplicationSignals();
    void updateHeaderTitle();

    QToolButton* m_toggleBtn {nullptr};
    QToolButton* m_quickAddBtn {nullptr};
    QWidget* m_body {nullptr};
    QTableWidget* m_table {nullptr};
    QLineEdit* m_nameInput {nullptr};
    QLineEdit* m_valueInput {nullptr};
    QComboBox* m_typeCombo {nullptr};
    QToolButton* m_commitBtn {nullptr};
    QLabel* m_feedbackLabel {nullptr};

    bool m_expanded {false};
    bool m_userToggled {false};
    bool m_refreshScheduled {false};
    bool m_populating {false};
    std::vector<VariableEntry> m_entries;
    std::vector<fastsignals::scoped_connection> m_connections;
};

}  // namespace Gui
