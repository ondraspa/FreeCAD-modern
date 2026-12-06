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
#include <QString>
#include <QStringList>
#include <fastsignals/connection.h>

#include <FCGlobal.h>

class QLabel;
class QLineEdit;
class QListWidget;
class QListWidgetItem;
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
 * Compact collapsible Configurations drawer embedded in the left Model pane
 * directly alongside the Variables drawer.
 *
 * Stores named design variants inside a standard native App::VarSet named
 * "Configurations" (using built-in PropertyEnumeration `ActiveConfiguration`
 * and PropertyString `ConfigurationTableJson`) so documents remain 100%
 * compatible with upstream FreeCAD .FCStd files.
 *
 * Switching configurations updates document VarSet values and native
 * `Suppressed` flags on PartDesign features / Assembly links / joints and
 * recomputes in one undoable transaction.
 */
class GuiExport QuickConfigurationPanel: public QFrame
{
    Q_OBJECT

public:
    struct ConfigSummary
    {
        QString name;
        int varCount {0};
        int suppressedCount {0};
        bool isActive {false};
    };

    static constexpr const char* kConfigStoreName = "Configurations";
    static constexpr const char* kActivePropName = "ActiveConfiguration";
    static constexpr const char* kTableJsonPropName = "ConfigurationTableJson";

    explicit QuickConfigurationPanel(QWidget* parent = nullptr);
    ~QuickConfigurationPanel() override = default;

    bool isExpanded() const;
    void setExpanded(bool expanded);
    int configurationCount() const;
    void refreshNow();

    /// Pure document-level helpers (callable headlessly and from unit tests).
    static bool isConfigStoreObject(const App::DocumentObject* obj);
    static App::VarSet* findConfigStore(App::Document* doc);
    static App::VarSet* findOrCreateConfigStore(App::Document* doc);
    static QStringList listConfigurations(App::Document* doc);
    static QString activeConfigurationName(App::Document* doc);
    static std::vector<ConfigSummary> summarizeConfigurations(App::Document* doc);

    /// Capture current document VarSet values and feature Suppressed states under `configName`.
    static bool captureCurrentConfiguration(
        App::Document* doc,
        const QString& configName,
        QString* errorOut = nullptr
    );

    /// Apply stored VarSet values and Suppressed flags for `configName` and recompute.
    static bool activateConfiguration(
        App::Document* doc,
        const QString& configName,
        QString* errorOut = nullptr
    );

    /// Delete `configName` from the document's Configurations table.
    static bool deleteConfiguration(App::Document* doc, const QString& configName);

Q_SIGNALS:
    void configurationsChanged();
    void activeConfigurationChanged(const QString& configName);

private Q_SLOTS:
    void onToggleExpanded();
    void onAddClicked();
    void onCommitAdd();
    void onCancelAdd();
    void onSaveCurrentClicked();
    void onConfigItemActivated(QListWidgetItem* item);

private:
    void scheduleRefresh();
    void rebuildList();
    void updateHeaderTitle();

    QToolButton* m_toggleButton {nullptr};
    QToolButton* m_saveButton {nullptr};
    QToolButton* m_addButton {nullptr};
    QWidget* m_bodyWidget {nullptr};
    QWidget* m_addRowWidget {nullptr};
    QLineEdit* m_nameEdit {nullptr};
    QToolButton* m_commitAddButton {nullptr};
    QToolButton* m_cancelAddButton {nullptr};
    QListWidget* m_listWidget {nullptr};
    QLabel* m_emptyHintLabel {nullptr};

    bool m_expanded {false};
    bool m_refreshScheduled {false};
    bool m_updatingUi {false};
    int m_configCount {0};

    fastsignals::scoped_connection m_connNewDoc;
    fastsignals::scoped_connection m_connDeleteDoc;
    fastsignals::scoped_connection m_connActiveDoc;
    fastsignals::scoped_connection m_connRecomputed;
};

}  // namespace Gui
