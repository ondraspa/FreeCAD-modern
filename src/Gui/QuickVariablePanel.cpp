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
#include <set>
#include <string>

#include <QAbstractItemView>
#include <QComboBox>
#include <QCoreApplication>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QLabel>
#include <QLineEdit>
#include <QRegularExpression>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/PropertyStandard.h>
#include <App/PropertyUnits.h>
#include <App/VarSet.h>
#include <Base/Exception.h>
#include <Base/Quantity.h>
#include <Gui/BitmapFactory.h>

#include "QuickConfigurationPanel.h"
#include "QuickVariablePanel.h"

namespace Gui
{

namespace
{

const char* propertyTypeForKind(QuickVariablePanel::VariableKind kind)
{
    switch (kind) {
        case QuickVariablePanel::VariableKind::Length:
            return "App::PropertyLength";
        case QuickVariablePanel::VariableKind::Angle:
            return "App::PropertyAngle";
        case QuickVariablePanel::VariableKind::Float:
            return "App::PropertyFloat";
        case QuickVariablePanel::VariableKind::Integer:
            return "App::PropertyInteger";
        case QuickVariablePanel::VariableKind::String:
            return "App::PropertyString";
    }
    return "App::PropertyLength";
}

QString typeLabelForProperty(const App::Property* prop)
{
    if (!prop) {
        return {};
    }
    if (prop->isDerivedFrom<App::PropertyLength>()) {
        return QStringLiteral("Length");
    }
    if (prop->isDerivedFrom<App::PropertyAngle>()) {
        return QStringLiteral("Angle");
    }
    if (prop->isDerivedFrom<App::PropertyQuantity>()) {
        return QStringLiteral("Quantity");
    }
    if (prop->isDerivedFrom<App::PropertyInteger>()) {
        return QStringLiteral("Int");
    }
    if (prop->isDerivedFrom<App::PropertyFloat>()) {
        return QStringLiteral("Float");
    }
    if (prop->isDerivedFrom<App::PropertyString>()) {
        return QStringLiteral("Text");
    }
    return QString::fromLatin1(prop->getTypeId().getName());
}

bool applyValueToProperty(App::Property* prop, const QString& rawText, QString* errorOut)
{
    if (!prop) {
        if (errorOut) {
            *errorOut = QCoreApplication::translate("QuickVariablePanel", "Property not found.");
        }
        return false;
    }

    const QString trimmed = rawText.trimmed();

    if (auto* qtyProp = dynamic_cast<App::PropertyQuantity*>(prop)) {
        bool plainOk = false;
        const double plainVal = trimmed.toDouble(&plainOk);
        if (plainOk) {
            qtyProp->setValue(plainVal);
            return true;
        }
        try {
            const Base::Quantity q = Base::Quantity::parse(trimmed.toStdString());
            if (!q.isValid()) {
                if (errorOut) {
                    *errorOut = QCoreApplication::translate("QuickVariablePanel", "Invalid quantity.");
                }
                return false;
            }
            if (!q.isDimensionless() && qtyProp->getUnit() != Base::Unit()
                && q.getUnit() != qtyProp->getUnit()) {
                if (errorOut) {
                    *errorOut = QCoreApplication::translate(
                        "QuickVariablePanel",
                        "Incompatible unit for this variable."
                    );
                }
                return false;
            }
            qtyProp->setValue(q.getValue());
            return true;
        }
        catch (const Base::Exception& e) {
            if (errorOut) {
                *errorOut = QString::fromUtf8(e.what());
            }
            return false;
        }
    }

    if (auto* floatProp = dynamic_cast<App::PropertyFloat*>(prop)) {
        bool ok = false;
        const double v = trimmed.toDouble(&ok);
        if (!ok) {
            if (errorOut) {
                *errorOut = QCoreApplication::translate("QuickVariablePanel", "Enter a valid number.");
            }
            return false;
        }
        floatProp->setValue(v);
        return true;
    }

    if (auto* intProp = dynamic_cast<App::PropertyInteger*>(prop)) {
        bool ok = false;
        const long v = trimmed.toLong(&ok);
        if (!ok) {
            if (errorOut) {
                *errorOut = QCoreApplication::translate("QuickVariablePanel", "Enter a valid integer.");
            }
            return false;
        }
        intProp->setValue(v);
        return true;
    }

    if (auto* strProp = dynamic_cast<App::PropertyString*>(prop)) {
        strProp->setValue(trimmed.toUtf8().constData());
        return true;
    }

    if (errorOut) {
        *errorOut = QCoreApplication::translate("QuickVariablePanel", "Unsupported property type.");
    }
    return false;
}

}  // namespace

QuickVariablePanel::QuickVariablePanel(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("QuickVariablePanel"));
    setFrameShape(QFrame::NoFrame);
    setAttribute(Qt::WA_StyledBackground, true);
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Maximum);

    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(0, 0, 0, 0);
    root->setSpacing(0);

    // Compact collapsible header strip
    auto* header = new QFrame(this);
    header->setObjectName(QStringLiteral("quickVarHeader"));
    auto* headerLayout = new QHBoxLayout(header);
    headerLayout->setContentsMargins(6, 3, 4, 3);
    headerLayout->setSpacing(4);

    m_toggleBtn = new QToolButton(header);
    m_toggleBtn->setObjectName(QStringLiteral("quickVarToggleBtn"));
    m_toggleBtn->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
    m_toggleBtn->setAutoRaise(true);
    m_toggleBtn->setIcon(BitmapFactory().iconFromTheme("VarSet"));
    m_toggleBtn->setIconSize(QSize(14, 14));
    m_toggleBtn->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    m_toggleBtn->setToolTip(tr("Show or hide document Variables (App::VarSet)"));
    connect(m_toggleBtn, &QToolButton::clicked, this, &QuickVariablePanel::onToggleExpanded);
    headerLayout->addWidget(m_toggleBtn, 1);

    m_quickAddBtn = new QToolButton(header);
    m_quickAddBtn->setObjectName(QStringLiteral("quickVarAddBtn"));
    m_quickAddBtn->setAutoRaise(true);
    m_quickAddBtn->setText(QStringLiteral("+"));
    m_quickAddBtn->setFixedSize(20, 20);
    m_quickAddBtn->setToolTip(tr("Add a new parametric variable (reference via #name)"));
    connect(m_quickAddBtn, &QToolButton::clicked, this, &QuickVariablePanel::onQuickAddClicked);
    headerLayout->addWidget(m_quickAddBtn);

    root->addWidget(header);

    // Collapsible drawer body
    m_body = new QWidget(this);
    m_body->setObjectName(QStringLiteral("quickVarBody"));
    auto* bodyLayout = new QVBoxLayout(m_body);
    bodyLayout->setContentsMargins(4, 3, 4, 4);
    bodyLayout->setSpacing(4);

    m_table = new QTableWidget(0, 3, m_body);
    m_table->setObjectName(QStringLiteral("quickVarTable"));
    m_table->setHorizontalHeaderLabels({tr("Variable"), tr("Value"), QString()});
    m_table->verticalHeader()->setVisible(false);
    m_table->verticalHeader()->setDefaultSectionSize(22);
    m_table->horizontalHeader()->setStretchLastSection(false);
    m_table->horizontalHeader()->setSectionResizeMode(0, QHeaderView::Stretch);
    m_table->horizontalHeader()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
    m_table->horizontalHeader()->setSectionResizeMode(2, QHeaderView::Fixed);
    m_table->setColumnWidth(2, 22);
    m_table->setSelectionMode(QAbstractItemView::SingleSelection);
    m_table->setSelectionBehavior(QAbstractItemView::SelectRows);
    m_table->setAlternatingRowColors(true);
    m_table->setEditTriggers(
        QAbstractItemView::DoubleClicked | QAbstractItemView::EditKeyPressed
        | QAbstractItemView::SelectedClicked
    );
    m_table->setMaximumHeight(140);
    m_table->setMinimumHeight(44);
    connect(m_table, &QTableWidget::itemChanged, this, &QuickVariablePanel::onTableItemChanged);
    bodyLayout->addWidget(m_table);

    // Inline quick-add bar
    auto* addRow = new QHBoxLayout();
    addRow->setContentsMargins(0, 0, 0, 0);
    addRow->setSpacing(3);

    m_nameInput = new QLineEdit(m_body);
    m_nameInput->setObjectName(QStringLiteral("quickVarNameInput"));
    m_nameInput->setPlaceholderText(tr("#name"));
    m_nameInput->setToolTip(tr("Variable name (referenced as #name in expressions)"));
    connect(m_nameInput, &QLineEdit::returnPressed, this, &QuickVariablePanel::onCommitAddVariable);
    addRow->addWidget(m_nameInput, 3);

    m_valueInput = new QLineEdit(m_body);
    m_valueInput->setObjectName(QStringLiteral("quickVarValueInput"));
    m_valueInput->setPlaceholderText(tr("10 mm"));
    m_valueInput->setToolTip(tr("Initial value (e.g. 25, 25 mm, 45 deg)"));
    connect(m_valueInput, &QLineEdit::returnPressed, this, &QuickVariablePanel::onCommitAddVariable);
    addRow->addWidget(m_valueInput, 2);

    m_typeCombo = new QComboBox(m_body);
    m_typeCombo->setObjectName(QStringLiteral("quickVarTypeCombo"));
    m_typeCombo->addItem(tr("mm"), static_cast<int>(VariableKind::Length));
    m_typeCombo->addItem(tr("deg"), static_cast<int>(VariableKind::Angle));
    m_typeCombo->addItem(tr("num"), static_cast<int>(VariableKind::Float));
    m_typeCombo->addItem(tr("int"), static_cast<int>(VariableKind::Integer));
    m_typeCombo->addItem(tr("txt"), static_cast<int>(VariableKind::String));
    m_typeCombo->setFixedWidth(58);
    m_typeCombo->setToolTip(tr("Variable unit / type"));
    addRow->addWidget(m_typeCombo);

    m_commitBtn = new QToolButton(m_body);
    m_commitBtn->setObjectName(QStringLiteral("quickVarCommitBtn"));
    m_commitBtn->setText(tr("Add"));
    m_commitBtn->setToolTip(tr("Create variable in document VarSet"));
    connect(m_commitBtn, &QToolButton::clicked, this, &QuickVariablePanel::onCommitAddVariable);
    addRow->addWidget(m_commitBtn);

    bodyLayout->addLayout(addRow);

    m_feedbackLabel = new QLabel(m_body);
    m_feedbackLabel->setObjectName(QStringLiteral("quickVarFeedback"));
    m_feedbackLabel->setWordWrap(true);
    m_feedbackLabel->hide();
    bodyLayout->addWidget(m_feedbackLabel);

    root->addWidget(m_body);
    m_body->setVisible(false);

    connectApplicationSignals();
    refreshNow();
}

bool QuickVariablePanel::isExpanded() const
{
    return m_expanded;
}

void QuickVariablePanel::setExpanded(bool expanded)
{
    m_expanded = expanded;
    m_body->setVisible(expanded);
    updateHeaderTitle();
}

int QuickVariablePanel::variableCount() const
{
    return static_cast<int>(m_entries.size());
}

bool QuickVariablePanel::isValidVariableName(const QString& name)
{
    static const QRegularExpression kIdentRe(QStringLiteral("^[A-Za-z_][A-Za-z0-9_]*$"));
    if (!kIdentRe.match(name).hasMatch()) {
        return false;
    }
    static const std::set<QString> kReserved = {
        QStringLiteral("Name"),
        QStringLiteral("Label"),
        QStringLiteral("Label2"),
        QStringLiteral("ExpressionEngine"),
        QStringLiteral("Placement"),
        QStringLiteral("Visibility"),
        QStringLiteral("Proxy"),
    };
    return !kReserved.contains(name);
}

App::VarSet* QuickVariablePanel::findOrCreateVarSet(App::Document* doc)
{
    if (!doc) {
        return nullptr;
    }

    App::VarSet* firstFound = nullptr;
    for (App::DocumentObject* obj : doc->getObjectsOfType(App::VarSet::getClassTypeId())) {
        auto* vs = freecad_cast<App::VarSet*>(obj);
        if (!vs || QuickConfigurationPanel::isConfigStoreObject(vs)) {
            continue;
        }
        const std::string name = vs->getNameInDocument();
        if (name == "Variables" || name == "VarSet") {
            return vs;
        }
        if (!firstFound) {
            firstFound = vs;
        }
    }
    if (firstFound) {
        return firstFound;
    }

    return freecad_cast<App::VarSet*>(doc->addObject("App::VarSet", "Variables"));
}

QString QuickVariablePanel::formatPropertyValue(const App::Property* prop)
{
    if (!prop) {
        return {};
    }
    if (const auto* qtyProp = dynamic_cast<const App::PropertyQuantity*>(prop)) {
        return QString::fromStdString(qtyProp->getQuantityValue().getUserString());
    }
    if (const auto* floatProp = dynamic_cast<const App::PropertyFloat*>(prop)) {
        return QString::number(floatProp->getValue(), 'g', 6);
    }
    if (const auto* intProp = dynamic_cast<const App::PropertyInteger*>(prop)) {
        return QString::number(intProp->getValue());
    }
    if (const auto* strProp = dynamic_cast<const App::PropertyString*>(prop)) {
        return QString::fromUtf8(strProp->getValue());
    }
    return {};
}

std::vector<QuickVariablePanel::VariableEntry> QuickVariablePanel::collectVariables(App::Document* doc)
{
    std::vector<VariableEntry> result;
    if (!doc) {
        return result;
    }

    for (App::DocumentObject* obj : doc->getObjectsOfType(App::VarSet::getClassTypeId())) {
        auto* vs = freecad_cast<App::VarSet*>(obj);
        if (!vs || !vs->getNameInDocument() || QuickConfigurationPanel::isConfigStoreObject(vs)) {
            continue;
        }

        const QString vsName = QString::fromUtf8(vs->getNameInDocument());
        std::vector<std::pair<const char*, App::Property*>> propList;
        vs->getPropertyNamedList(propList);

        for (const auto& [propName, prop] : propList) {
            if (!propName || !prop || !prop->testStatus(App::Property::PropDynamic)) {
                continue;
            }
            const QString qPropName = QString::fromUtf8(propName);
            VariableEntry entry;
            entry.varSet = vs;
            entry.varSetName = vsName;
            entry.name = qPropName;
            entry.displayValue = formatPropertyValue(prop);
            entry.expressionRef = vsName + QLatin1Char('.') + qPropName;
            entry.typeLabel = typeLabelForProperty(prop);
            result.push_back(std::move(entry));
        }
    }

    std::sort(result.begin(), result.end(), [](const VariableEntry& a, const VariableEntry& b) {
        const int cmp = a.name.compare(b.name, Qt::CaseInsensitive);
        if (cmp != 0) {
            return cmp < 0;
        }
        return a.varSetName < b.varSetName;
    });
    return result;
}

bool QuickVariablePanel::addVariable(
    App::Document* doc,
    const QString& rawName,
    const QString& valueText,
    VariableKind kind,
    QString* errorOut
)
{
    if (!doc) {
        if (errorOut) {
            *errorOut = QCoreApplication::translate("QuickVariablePanel", "No active document.");
        }
        return false;
    }

    QString name = rawName.trimmed();
    if (name.startsWith(QLatin1Char('#'))) {
        name.remove(0, 1);
    }
    if (!isValidVariableName(name)) {
        if (errorOut) {
            *errorOut = QCoreApplication::translate(
                "QuickVariablePanel",
                "Use letters, numbers, and '_' starting with a letter."
            );
        }
        return false;
    }

    const QString effectiveVal = valueText.trimmed().isEmpty()
        ? (kind == VariableKind::String ? QString() : QStringLiteral("0"))
        : valueText.trimmed();

    App::VarSet* vs = findOrCreateVarSet(doc);
    if (!vs) {
        if (errorOut) {
            *errorOut = QCoreApplication::translate("QuickVariablePanel", "Could not create VarSet.");
        }
        return false;
    }

    const std::string nameUtf8 = name.toUtf8().constData();
    if (vs->getPropertyByName(nameUtf8.c_str()) != nullptr) {
        if (errorOut) {
            *errorOut = QCoreApplication::translate(
                "QuickVariablePanel",
                "Variable '%1' already exists."
            ).arg(name);
        }
        return false;
    }

    doc->openTransaction("Add Variable");
    try {
        App::Property* prop = vs->addDynamicProperty(
            propertyTypeForKind(kind),
            nameUtf8.c_str(),
            "Variables"
        );
        if (!prop || !applyValueToProperty(prop, effectiveVal, errorOut)) {
            if (prop) {
                vs->removeDynamicProperty(nameUtf8.c_str());
            }
            doc->abortTransaction();
            return false;
        }
        doc->recompute();
        doc->commitTransaction();
        return true;
    }
    catch (const Base::Exception& e) {
        doc->abortTransaction();
        if (errorOut) {
            *errorOut = QString::fromUtf8(e.what());
        }
        return false;
    }
}

bool QuickVariablePanel::updateVariableValue(
    App::VarSet* varSet,
    const QString& name,
    const QString& valueText,
    QString* errorOut
)
{
    if (!varSet || !varSet->getDocument()) {
        return false;
    }
    App::Document* doc = varSet->getDocument();
    const std::string nameUtf8 = name.toUtf8().constData();
    App::Property* prop = varSet->getPropertyByName(nameUtf8.c_str());
    if (!prop) {
        return false;
    }

    doc->openTransaction("Edit Variable");
    if (!applyValueToProperty(prop, valueText, errorOut)) {
        doc->abortTransaction();
        return false;
    }
    doc->recompute();
    doc->commitTransaction();
    return true;
}

bool QuickVariablePanel::removeVariable(App::VarSet* varSet, const QString& name)
{
    if (!varSet || !varSet->getDocument()) {
        return false;
    }
    App::Document* doc = varSet->getDocument();
    const std::string nameUtf8 = name.toUtf8().constData();
    if (!varSet->getPropertyByName(nameUtf8.c_str())) {
        return false;
    }

    doc->openTransaction("Remove Variable");
    const bool removed = varSet->removeDynamicProperty(nameUtf8.c_str());
    if (removed) {
        doc->recompute();
        doc->commitTransaction();
    }
    else {
        doc->abortTransaction();
    }
    return removed;
}

void QuickVariablePanel::connectApplicationSignals()
{
    auto& app = App::GetApplication();
    const auto trigger = [this](const auto&...) {
        scheduleRefresh();
    };
    m_connections.emplace_back(app.signalActiveDocument.connect(trigger));
    m_connections.emplace_back(app.signalNewDocument.connect(trigger));
    m_connections.emplace_back(app.signalDeletedDocument.connect(trigger));
    m_connections.emplace_back(app.signalNewObject.connect(trigger));
    m_connections.emplace_back(app.signalDeletedObject.connect(trigger));
    m_connections.emplace_back(app.signalChangedObject.connect(
        [this](const App::DocumentObject& obj, const App::Property&) {
            if (obj.isDerivedFrom<App::VarSet>()) {
                scheduleRefresh();
            }
        }
    ));
    m_connections.emplace_back(app.signalAppendDynamicProperty.connect(trigger));
    m_connections.emplace_back(app.signalRemoveDynamicProperty.connect(trigger));
    m_connections.emplace_back(app.signalRenameDynamicProperty.connect(trigger));
}

void QuickVariablePanel::scheduleRefresh()
{
    if (m_refreshScheduled) {
        return;
    }
    m_refreshScheduled = true;
    QTimer::singleShot(0, this, [this]() {
        m_refreshScheduled = false;
        refreshNow();
    });
}

void QuickVariablePanel::updateHeaderTitle()
{
    const QString arrow = m_expanded ? QStringLiteral("▾ ") : QStringLiteral("▸ ");
    m_toggleBtn->setText(
        QStringLiteral("%1%2 (%3)").arg(arrow, tr("Variables")).arg(m_entries.size())
    );
}

void QuickVariablePanel::refreshNow()
{
    App::Document* doc = App::GetApplication().getActiveDocument();
    m_entries = collectVariables(doc);

    m_populating = true;
    m_table->setRowCount(static_cast<int>(m_entries.size()));

    for (int row = 0; row < static_cast<int>(m_entries.size()); ++row) {
        const auto& entry = m_entries[row];

        auto* nameItem = new QTableWidgetItem(QStringLiteral("#%1").arg(entry.name));
        nameItem->setFlags(nameItem->flags() & ~Qt::ItemIsEditable);
        nameItem->setToolTip(
            tr("Expression: %1 (type #%2 in any expression box)")
                .arg(entry.expressionRef, entry.name)
        );
        m_table->setItem(row, 0, nameItem);

        auto* valItem = new QTableWidgetItem(entry.displayValue);
        valItem->setTextAlignment(Qt::AlignRight | Qt::AlignVCenter);
        valItem->setToolTip(tr("Double-click to edit (%1)").arg(entry.typeLabel));
        m_table->setItem(row, 1, valItem);

        auto* delBtn = new QToolButton(m_table);
        delBtn->setObjectName(QStringLiteral("quickVarDeleteBtn"));
        delBtn->setAutoRaise(true);
        delBtn->setText(QStringLiteral("×"));
        delBtn->setToolTip(tr("Delete variable #%1").arg(entry.name));
        App::VarSet* vs = entry.varSet;
        const QString varName = entry.name;
        connect(delBtn, &QToolButton::clicked, this, [this, vs, varName]() {
            if (removeVariable(vs, varName)) {
                m_feedbackLabel->hide();
                refreshNow();
            }
        });
        m_table->setCellWidget(row, 2, delBtn);
    }

    m_populating = false;

    const bool hasDoc = doc != nullptr;
    m_quickAddBtn->setEnabled(hasDoc);
    m_nameInput->setEnabled(hasDoc);
    m_valueInput->setEnabled(hasDoc);
    m_typeCombo->setEnabled(hasDoc);
    m_commitBtn->setEnabled(hasDoc);

    // Auto-expand once if the active document already has variables and the user hasn't collapsed it
    if (!m_userToggled && !m_entries.empty() && !m_expanded) {
        m_expanded = true;
        m_body->setVisible(true);
    }

    updateHeaderTitle();
    Q_EMIT variablesChanged();
}

void QuickVariablePanel::onToggleExpanded()
{
    m_userToggled = true;
    setExpanded(!m_expanded);
}

void QuickVariablePanel::onQuickAddClicked()
{
    m_userToggled = true;
    setExpanded(true);
    m_nameInput->setFocus();
    m_nameInput->selectAll();
}

void QuickVariablePanel::onCommitAddVariable()
{
    App::Document* doc = App::GetApplication().getActiveDocument();
    const auto kind = static_cast<VariableKind>(m_typeCombo->currentData().toInt());
    QString err;
    if (!addVariable(doc, m_nameInput->text(), m_valueInput->text(), kind, &err)) {
        m_feedbackLabel->setText(err);
        m_feedbackLabel->show();
        return;
    }

    m_feedbackLabel->hide();
    m_nameInput->clear();
    m_valueInput->clear();
    m_nameInput->setFocus();
    refreshNow();
}

void QuickVariablePanel::onTableItemChanged(QTableWidgetItem* item)
{
    if (m_populating || !item || item->column() != 1) {
        return;
    }
    const int row = item->row();
    if (row < 0 || row >= static_cast<int>(m_entries.size())) {
        return;
    }

    QString err;
    const auto& entry = m_entries[row];
    if (!updateVariableValue(entry.varSet, entry.name, item->text(), &err)) {
        m_feedbackLabel->setText(err);
        m_feedbackLabel->show();
    }
    else {
        m_feedbackLabel->hide();
    }
    refreshNow();
}

}  // namespace Gui

#include "moc_QuickVariablePanel.cpp"
