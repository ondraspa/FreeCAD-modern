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

#include <QFont>
#include <QHBoxLayout>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/PropertyStandard.h>
#include <App/VarSet.h>

#include "QuickConfigurationPanel.h"
#include "QuickVariablePanel.h"

namespace Gui
{

namespace
{

constexpr int kConfigNameRole = Qt::UserRole + 1;

QJsonObject readConfigTable(App::VarSet* store)
{
    if (!store) {
        return {};
    }
    auto* jsonProp = dynamic_cast<App::PropertyString*>(
        store->getPropertyByName(QuickConfigurationPanel::kTableJsonPropName)
    );
    if (!jsonProp) {
        return {};
    }
    const QByteArray raw = QByteArray(jsonProp->getValue());
    if (raw.trimmed().isEmpty()) {
        return {};
    }
    QJsonParseError err;
    const QJsonDocument doc = QJsonDocument::fromJson(raw, &err);
    if (err.error != QJsonParseError::NoError || !doc.isObject()) {
        return {};
    }
    return doc.object();
}

void writeConfigTableAndEnum(App::VarSet* store, const QJsonObject& table, const QString& activeName)
{
    if (!store) {
        return;
    }
    auto* jsonProp = dynamic_cast<App::PropertyString*>(
        store->getPropertyByName(QuickConfigurationPanel::kTableJsonPropName)
    );
    if (!jsonProp) {
        jsonProp = static_cast<App::PropertyString*>(store->addDynamicProperty(
            "App::PropertyString",
            QuickConfigurationPanel::kTableJsonPropName,
            "Configurations",
            "Serialized configuration variants (JSON)"
        ));
    }
    const QByteArray compact = QJsonDocument(table).toJson(QJsonDocument::Compact);
    jsonProp->setValue(compact.constData());

    auto* enumProp = dynamic_cast<App::PropertyEnumeration*>(
        store->getPropertyByName(QuickConfigurationPanel::kActivePropName)
    );
    if (!enumProp) {
        enumProp = static_cast<App::PropertyEnumeration*>(store->addDynamicProperty(
            "App::PropertyEnumeration",
            QuickConfigurationPanel::kActivePropName,
            "Configurations",
            "Currently active design configuration"
        ));
    }

    QStringList names = table.keys();
    names.sort(Qt::CaseInsensitive);
    if (names.isEmpty()) {
        names << QStringLiteral("Default");
    }

    std::vector<std::string> enumStrings;
    enumStrings.reserve(static_cast<size_t>(names.size()));
    int activeIdx = 0;
    for (int i = 0; i < names.size(); ++i) {
        enumStrings.push_back(names[i].toStdString());
        if (names[i] == activeName) {
            activeIdx = i;
        }
    }
    enumProp->setEnums(enumStrings);
    enumProp->setValue(static_cast<long>(activeIdx));
}

QJsonObject snapshotDocumentState(App::Document* doc)
{
    QJsonObject entry;
    QJsonObject varsObj;
    QJsonObject suppObj;
    if (!doc) {
        return entry;
    }

    // 1. Snapshot every user variable from all non-Configuration App::VarSet objects
    const auto vars = QuickVariablePanel::collectVariables(doc);
    for (const auto& v : vars) {
        if (!v.varSet || QuickConfigurationPanel::isConfigStoreObject(v.varSet)) {
            continue;
        }
        const QString key = v.varSetName + QLatin1Char('.') + v.name;
        varsObj.insert(key, v.displayValue);
    }

    // 2. Snapshot native Suppressed flags on features / joints / links
    for (App::DocumentObject* obj : doc->getObjects()) {
        if (!obj || QuickConfigurationPanel::isConfigStoreObject(obj)) {
            continue;
        }
        if (auto* suppProp = dynamic_cast<App::PropertyBool*>(obj->getPropertyByName("Suppressed"))) {
            suppObj.insert(QString::fromUtf8(obj->getNameInDocument()), suppProp->getValue());
        }
    }

    entry.insert(QStringLiteral("vars"), varsObj);
    entry.insert(QStringLiteral("suppressed"), suppObj);
    return entry;
}

}  // namespace

QuickConfigurationPanel::QuickConfigurationPanel(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("QuickConfigurationPanel"));
    setFrameShape(QFrame::NoFrame);
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Maximum);

    auto* rootLayout = new QVBoxLayout(this);
    rootLayout->setContentsMargins(0, 2, 0, 2);
    rootLayout->setSpacing(2);

    // Header bar matching QuickVariablePanel
    auto* headerWidget = new QWidget(this);
    headerWidget->setObjectName(QStringLiteral("quickConfigHeader"));
    auto* headerLayout = new QHBoxLayout(headerWidget);
    headerLayout->setContentsMargins(4, 2, 4, 2);
    headerLayout->setSpacing(4);

    m_toggleButton = new QToolButton(headerWidget);
    m_toggleButton->setObjectName(QStringLiteral("quickConfigToggleButton"));
    m_toggleButton->setAutoRaise(true);
    m_toggleButton->setToolButtonStyle(Qt::ToolButtonTextOnly);
    m_toggleButton->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    m_toggleButton->setCursor(Qt::PointingHandCursor);
    connect(m_toggleButton, &QToolButton::clicked, this, &QuickConfigurationPanel::onToggleExpanded);
    headerLayout->addWidget(m_toggleButton, 1);

    m_saveButton = new QToolButton(headerWidget);
    m_saveButton->setObjectName(QStringLiteral("quickConfigSaveButton"));
    m_saveButton->setText(tr("Save"));
    m_saveButton->setToolTip(tr("Update active configuration with current variables and suppressions"));
    m_saveButton->setAutoRaise(true);
    m_saveButton->setCursor(Qt::PointingHandCursor);
    connect(m_saveButton, &QToolButton::clicked, this, &QuickConfigurationPanel::onSaveCurrentClicked);
    headerLayout->addWidget(m_saveButton);

    m_addButton = new QToolButton(headerWidget);
    m_addButton->setObjectName(QStringLiteral("quickConfigAddButton"));
    m_addButton->setText(QStringLiteral("+"));
    m_addButton->setToolTip(tr("Snapshot current design state as a new configuration"));
    m_addButton->setAutoRaise(true);
    m_addButton->setCursor(Qt::PointingHandCursor);
    connect(m_addButton, &QToolButton::clicked, this, &QuickConfigurationPanel::onAddClicked);
    headerLayout->addWidget(m_addButton);

    rootLayout->addWidget(headerWidget);

    // Collapsible body
    m_bodyWidget = new QWidget(this);
    m_bodyWidget->setObjectName(QStringLiteral("quickConfigBody"));
    auto* bodyLayout = new QVBoxLayout(m_bodyWidget);
    bodyLayout->setContentsMargins(4, 2, 4, 4);
    bodyLayout->setSpacing(4);

    // Inline add row
    m_addRowWidget = new QWidget(m_bodyWidget);
    m_addRowWidget->setObjectName(QStringLiteral("quickConfigAddRow"));
    auto* addRowLayout = new QHBoxLayout(m_addRowWidget);
    addRowLayout->setContentsMargins(0, 0, 0, 0);
    addRowLayout->setSpacing(3);

    m_nameEdit = new QLineEdit(m_addRowWidget);
    m_nameEdit->setObjectName(QStringLiteral("quickConfigNameEdit"));
    m_nameEdit->setPlaceholderText(tr("Configuration name…"));
    connect(m_nameEdit, &QLineEdit::returnPressed, this, &QuickConfigurationPanel::onCommitAdd);
    addRowLayout->addWidget(m_nameEdit, 1);

    m_commitAddButton = new QToolButton(m_addRowWidget);
    m_commitAddButton->setObjectName(QStringLiteral("quickConfigCommitAddBtn"));
    m_commitAddButton->setText(QStringLiteral("✓"));
    m_commitAddButton->setToolTip(tr("Create configuration"));
    connect(m_commitAddButton, &QToolButton::clicked, this, &QuickConfigurationPanel::onCommitAdd);
    addRowLayout->addWidget(m_commitAddButton);

    m_cancelAddButton = new QToolButton(m_addRowWidget);
    m_cancelAddButton->setObjectName(QStringLiteral("quickConfigCancelAddBtn"));
    m_cancelAddButton->setText(QStringLiteral("✕"));
    m_cancelAddButton->setToolTip(tr("Cancel"));
    connect(m_cancelAddButton, &QToolButton::clicked, this, &QuickConfigurationPanel::onCancelAdd);
    addRowLayout->addWidget(m_cancelAddButton);

    m_addRowWidget->hide();
    bodyLayout->addWidget(m_addRowWidget);

    // Configurations list
    m_listWidget = new QListWidget(m_bodyWidget);
    m_listWidget->setObjectName(QStringLiteral("quickConfigList"));
    m_listWidget->setSelectionMode(QAbstractItemView::SingleSelection);
    m_listWidget->setMaximumHeight(130);
    m_listWidget->setSpacing(1);
    connect(
        m_listWidget,
        &QListWidget::itemClicked,
        this,
        &QuickConfigurationPanel::onConfigItemActivated
    );
    bodyLayout->addWidget(m_listWidget);

    m_emptyHintLabel = new QLabel(
        tr("Click + to capture variables & suppressed features as a named configuration."),
        m_bodyWidget
    );
    m_emptyHintLabel->setObjectName(QStringLiteral("quickConfigEmptyHint"));
    m_emptyHintLabel->setWordWrap(true);
    m_emptyHintLabel->setStyleSheet(QStringLiteral("color: palette(placeholder-text); font-size: 11px;"));
    bodyLayout->addWidget(m_emptyHintLabel);

    m_bodyWidget->hide();
    rootLayout->addWidget(m_bodyWidget);

    m_connNewDoc = App::GetApplication().signalNewDocument.connect(
        [this](const App::Document&, bool) { scheduleRefresh(); }
    );
    m_connDeleteDoc = App::GetApplication().signalDeleteDocument.connect(
        [this](const App::Document&) { scheduleRefresh(); }
    );
    m_connActiveDoc = App::GetApplication().signalActiveDocument.connect(
        [this](const App::Document&) { scheduleRefresh(); }
    );
    m_connRecomputed = App::GetApplication().signalRecomputed.connect(
        [this](const App::Document&) { scheduleRefresh(); }
    );

    refreshNow();
}

bool QuickConfigurationPanel::isConfigStoreObject(const App::DocumentObject* obj)
{
    if (!obj || !obj->isDerivedFrom<App::VarSet>()) {
        return false;
    }
    return obj->getPropertyByName(kTableJsonPropName) != nullptr
        || std::string_view(obj->getNameInDocument()) == kConfigStoreName;
}

App::VarSet* QuickConfigurationPanel::findConfigStore(App::Document* doc)
{
    if (!doc) {
        return nullptr;
    }
    if (auto* direct = dynamic_cast<App::VarSet*>(doc->getObject(kConfigStoreName))) {
        return direct;
    }
    for (App::DocumentObject* obj : doc->getObjects()) {
        if (isConfigStoreObject(obj)) {
            return static_cast<App::VarSet*>(obj);
        }
    }
    return nullptr;
}

App::VarSet* QuickConfigurationPanel::findOrCreateConfigStore(App::Document* doc)
{
    if (!doc) {
        return nullptr;
    }
    if (auto* existing = findConfigStore(doc)) {
        return existing;
    }
    auto* store = doc->addObject<App::VarSet>(kConfigStoreName);
    if (store) {
        store->Label.setValue(kConfigStoreName);
    }
    return store;
}

QStringList QuickConfigurationPanel::listConfigurations(App::Document* doc)
{
    auto* store = findConfigStore(doc);
    if (!store) {
        return {};
    }
    QStringList names = readConfigTable(store).keys();
    names.sort(Qt::CaseInsensitive);
    return names;
}

QString QuickConfigurationPanel::activeConfigurationName(App::Document* doc)
{
    auto* store = findConfigStore(doc);
    if (!store) {
        return {};
    }
    auto* enumProp = dynamic_cast<App::PropertyEnumeration*>(
        store->getPropertyByName(kActivePropName)
    );
    if (!enumProp || !enumProp->isValid()) {
        return {};
    }
    const char* cur = enumProp->getValueAsString();
    return cur ? QString::fromUtf8(cur) : QString();
}

std::vector<QuickConfigurationPanel::ConfigSummary> QuickConfigurationPanel::summarizeConfigurations(
    App::Document* doc
)
{
    std::vector<ConfigSummary> result;
    auto* store = findConfigStore(doc);
    if (!store) {
        return result;
    }
    const QJsonObject table = readConfigTable(store);
    const QString active = activeConfigurationName(doc);
    QStringList names = table.keys();
    names.sort(Qt::CaseInsensitive);

    result.reserve(static_cast<size_t>(names.size()));
    for (const QString& name : names) {
        ConfigSummary s;
        s.name = name;
        s.isActive = (name == active);
        const QJsonObject entry = table.value(name).toObject();
        s.varCount = entry.value(QStringLiteral("vars")).toObject().size();
        const QJsonObject supp = entry.value(QStringLiteral("suppressed")).toObject();
        int suppressedTrue = 0;
        for (auto it = supp.begin(); it != supp.end(); ++it) {
            if (it.value().toBool(false)) {
                ++suppressedTrue;
            }
        }
        s.suppressedCount = suppressedTrue;
        result.push_back(std::move(s));
    }
    return result;
}

bool QuickConfigurationPanel::captureCurrentConfiguration(
    App::Document* doc,
    const QString& configName,
    QString* errorOut
)
{
    const QString trimmed = configName.trimmed();
    if (!doc || trimmed.isEmpty()) {
        if (errorOut) {
            *errorOut = tr("Configuration name cannot be empty.");
        }
        return false;
    }

    doc->openTransaction("Save configuration");
    App::VarSet* store = findOrCreateConfigStore(doc);
    if (!store) {
        doc->abortTransaction();
        return false;
    }

    QJsonObject table = readConfigTable(store);
    // If creating the first custom variant on a brand-new table, also preserve current state under Default
    if (table.isEmpty() && trimmed != QStringLiteral("Default")) {
        table.insert(QStringLiteral("Default"), snapshotDocumentState(doc));
    }
    table.insert(trimmed, snapshotDocumentState(doc));
    writeConfigTableAndEnum(store, table, trimmed);
    doc->commitTransaction();
    return true;
}

bool QuickConfigurationPanel::activateConfiguration(
    App::Document* doc,
    const QString& configName,
    QString* errorOut
)
{
    if (!doc || configName.trimmed().isEmpty()) {
        return false;
    }
    App::VarSet* store = findConfigStore(doc);
    if (!store) {
        if (errorOut) {
            *errorOut = tr("No Configurations table found in document.");
        }
        return false;
    }

    const QJsonObject table = readConfigTable(store);
    if (!table.contains(configName)) {
        if (errorOut) {
            *errorOut = tr("Configuration '%1' does not exist.").arg(configName);
        }
        return false;
    }

    const QJsonObject entry = table.value(configName).toObject();
    const QJsonObject varsObj = entry.value(QStringLiteral("vars")).toObject();
    const QJsonObject suppObj = entry.value(QStringLiteral("suppressed")).toObject();

    const std::string txnTitle = tr("Switch Configuration: %1").arg(configName).toStdString();
    doc->openTransaction(txnTitle.c_str());

    // 1. Apply stored VarSet values
    for (auto it = varsObj.begin(); it != varsObj.end(); ++it) {
        const QString fullKey = it.key();
        const int dot = fullKey.indexOf(QLatin1Char('.'));
        if (dot <= 0) {
            continue;
        }
        const QString vsName = fullKey.left(dot);
        const QString propName = fullKey.mid(dot + 1);
        auto* vs = dynamic_cast<App::VarSet*>(doc->getObject(vsName.toUtf8().constData()));
        if (vs && !isConfigStoreObject(vs)) {
            QuickVariablePanel::updateVariableValue(vs, propName, it.value().toString());
        }
    }

    // 2. Apply stored Suppressed flags
    for (auto it = suppObj.begin(); it != suppObj.end(); ++it) {
        App::DocumentObject* obj = doc->getObject(it.key().toUtf8().constData());
        if (!obj) {
            continue;
        }
        if (auto* suppProp = dynamic_cast<App::PropertyBool*>(obj->getPropertyByName("Suppressed"))) {
            suppProp->setValue(it.value().toBool(false));
        }
    }

    writeConfigTableAndEnum(store, table, configName);
    doc->recompute();
    doc->commitTransaction();
    return true;
}

bool QuickConfigurationPanel::deleteConfiguration(App::Document* doc, const QString& configName)
{
    App::VarSet* store = findConfigStore(doc);
    if (!store) {
        return false;
    }
    QJsonObject table = readConfigTable(store);
    if (!table.contains(configName)) {
        return false;
    }
    doc->openTransaction("Delete configuration");
    table.remove(configName);
    QString nextActive = activeConfigurationName(doc);
    if (nextActive == configName) {
        QStringList keys = table.keys();
        keys.sort(Qt::CaseInsensitive);
        nextActive = keys.isEmpty() ? QStringLiteral("Default") : keys.first();
    }
    writeConfigTableAndEnum(store, table, nextActive);
    doc->commitTransaction();
    return true;
}

bool QuickConfigurationPanel::isExpanded() const
{
    return m_expanded;
}

void QuickConfigurationPanel::setExpanded(bool expanded)
{
    m_expanded = expanded;
    if (m_bodyWidget) {
        m_bodyWidget->setVisible(m_expanded);
    }
    updateHeaderTitle();
}

int QuickConfigurationPanel::configurationCount() const
{
    return m_configCount;
}

void QuickConfigurationPanel::refreshNow()
{
    m_refreshScheduled = false;
    rebuildList();
    updateHeaderTitle();
}

void QuickConfigurationPanel::scheduleRefresh()
{
    if (m_refreshScheduled) {
        return;
    }
    m_refreshScheduled = true;
    QTimer::singleShot(0, this, &QuickConfigurationPanel::refreshNow);
}

void QuickConfigurationPanel::updateHeaderTitle()
{
    if (!m_toggleButton) {
        return;
    }
    const QString arrow = m_expanded ? QStringLiteral("▾") : QStringLiteral("▸");
    const QString active = activeConfigurationName(App::GetApplication().getActiveDocument());
    if (!active.isEmpty() && m_configCount > 0) {
        m_toggleButton->setText(
            tr("%1 Configurations (%2) · %3").arg(arrow).arg(m_configCount).arg(active)
        );
    }
    else {
        m_toggleButton->setText(tr("%1 Configurations (%2)").arg(arrow).arg(m_configCount));
    }
    if (m_saveButton) {
        m_saveButton->setVisible(m_expanded && m_configCount > 0);
    }
}

void QuickConfigurationPanel::rebuildList()
{
    if (!m_listWidget) {
        return;
    }
    m_updatingUi = true;
    m_listWidget->clear();

    App::Document* doc = App::GetApplication().getActiveDocument();
    const auto summaries = summarizeConfigurations(doc);
    m_configCount = static_cast<int>(summaries.size());

    for (const auto& s : summaries) {
        auto* item = new QListWidgetItem(m_listWidget);
        item->setData(kConfigNameRole, s.name);

        QString text = s.isActive ? (QStringLiteral("✓ ") + s.name) : (QStringLiteral("   ") + s.name);
        if (s.varCount > 0 || s.suppressedCount > 0) {
            QStringList meta;
            if (s.varCount > 0) {
                meta << tr("%1 var").arg(s.varCount);
            }
            if (s.suppressedCount > 0) {
                meta << tr("%1 suppressed").arg(s.suppressedCount);
            }
            text += QStringLiteral("   (%1)").arg(meta.join(QStringLiteral(", ")));
        }
        item->setText(text);
        if (s.isActive) {
            QFont f = item->font();
            f.setBold(true);
            item->setFont(f);
            item->setSelected(true);
        }
    }

    const bool hasItems = (m_configCount > 0);
    m_listWidget->setVisible(hasItems);
    if (m_emptyHintLabel) {
        m_emptyHintLabel->setVisible(!hasItems);
    }
    m_updatingUi = false;
}

void QuickConfigurationPanel::onToggleExpanded()
{
    setExpanded(!m_expanded);
}

void QuickConfigurationPanel::onAddClicked()
{
    if (!m_expanded) {
        setExpanded(true);
    }
    if (m_addRowWidget && m_nameEdit) {
        m_addRowWidget->show();
        const int nextNum = m_configCount + 1;
        m_nameEdit->setText(
            m_configCount == 0 ? QStringLiteral("Default")
                               : QStringLiteral("Config_%1").arg(nextNum)
        );
        m_nameEdit->selectAll();
        m_nameEdit->setFocus();
    }
}

void QuickConfigurationPanel::onCommitAdd()
{
    if (!m_nameEdit) {
        return;
    }
    App::Document* doc = App::GetApplication().getActiveDocument();
    const QString name = m_nameEdit->text().trimmed();
    if (doc && !name.isEmpty()) {
        if (captureCurrentConfiguration(doc, name)) {
            if (m_addRowWidget) {
                m_addRowWidget->hide();
            }
            refreshNow();
            Q_EMIT configurationsChanged();
            Q_EMIT activeConfigurationChanged(name);
        }
    }
}

void QuickConfigurationPanel::onCancelAdd()
{
    if (m_addRowWidget) {
        m_addRowWidget->hide();
    }
}

void QuickConfigurationPanel::onSaveCurrentClicked()
{
    App::Document* doc = App::GetApplication().getActiveDocument();
    const QString active = activeConfigurationName(doc);
    if (doc && !active.isEmpty()) {
        captureCurrentConfiguration(doc, active);
        refreshNow();
        Q_EMIT configurationsChanged();
    }
}

void QuickConfigurationPanel::onConfigItemActivated(QListWidgetItem* item)
{
    if (m_updatingUi || !item) {
        return;
    }
    App::Document* doc = App::GetApplication().getActiveDocument();
    const QString name = item->data(kConfigNameRole).toString();
    if (doc && !name.isEmpty()) {
        if (activateConfiguration(doc, name)) {
            refreshNow();
            Q_EMIT activeConfigurationChanged(name);
        }
    }
}

}  // namespace Gui
