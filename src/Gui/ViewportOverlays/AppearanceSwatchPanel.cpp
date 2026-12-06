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

#include <QGridLayout>
#include <QHBoxLayout>
#include <QIcon>
#include <QLabel>
#include <QPainter>
#include <QPen>
#include <QPixmap>
#include <QPushButton>
#include <QStyle>
#include <QToolButton>
#include <QVBoxLayout>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/Material.h>
#include <App/PropertyStandard.h>
#include <Base/Color.h>
#include <Base/Parameter.h>
#include <Gui/Application.h>
#include <Gui/Document.h>
#include <Gui/MDIView.h>
#include <Gui/Selection/SelectionObject.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Gui/ViewProviderGeometryObject.h>

#include "AppearanceSwatchPanel.h"

namespace Gui
{

namespace
{

Base::Color toBaseColor(const QColor& c)
{
    return Base::Color(
        static_cast<float>(c.redF()),
        static_cast<float>(c.greenF()),
        static_cast<float>(c.blueF()),
        0.0f
    );
}

unsigned long packRgbColor(int r, int g, int b)
{
    return (static_cast<unsigned long>(r & 0xFF) << 24)
        | (static_cast<unsigned long>(g & 0xFF) << 16)
        | (static_cast<unsigned long>(b & 0xFF) << 8)
        | 0xFFUL;
}

App::Material buildAppMaterial(const AppearanceSwatchPanel::MaterialSwatch& sw)
{
    App::Material mat(App::Material::USER_DEFINED);
    mat.diffuseColor = toBaseColor(sw.diffuse);
    mat.ambientColor = Base::Color(
        static_cast<float>(sw.diffuse.redF() * 0.28),
        static_cast<float>(sw.diffuse.greenF() * 0.28),
        static_cast<float>(sw.diffuse.blueF() * 0.28),
        0.0f
    );
    mat.specularColor = toBaseColor(sw.specular);
    mat.emissiveColor = Base::Color(0.0f, 0.0f, 0.0f, 0.0f);
    mat.shininess = std::clamp(sw.shininess, 0.0f, 1.0f);
    mat.transparency = std::clamp(sw.transparency, 0.0f, 1.0f);
    return mat;
}

View3DInventorViewer* resolveActiveViewer()
{
    if (!Application::Instance) {
        return nullptr;
    }
    Gui::Document* gdoc = Application::Instance->activeDocument();
    if (!gdoc) {
        return nullptr;
    }
    if (auto* v3d = dynamic_cast<View3DInventor*>(gdoc->getActiveView())) {
        return v3d->getViewer();
    }
    return nullptr;
}

int parseFaceIndex(const std::string& subElement)
{
    const auto dot = subElement.rfind('.');
    const std::string leaf = (dot != std::string::npos) ? subElement.substr(dot + 1) : subElement;
    if (!leaf.starts_with("Face")) {
        return -1;
    }
    try {
        const int idx = std::stoi(leaf.substr(4));
        return idx >= 1 ? (idx - 1) : -1;
    }
    catch (...) {
        return -1;
    }
}

}  // namespace

const std::vector<AppearanceSwatchPanel::MaterialSwatch>& AppearanceSwatchPanel::presets()
{
    static const std::vector<MaterialSwatch> list = {
        {QStringLiteral("al_brushed"),
         QStringLiteral("Aluminum"),
         QStringLiteral("Metals"),
         QColor(0xC8, 0xD0, 0xD8),
         QColor(0xF0, 0xF4, 0xF8),
         0.68f,
         0.0f,
         2700.0},
        {QStringLiteral("steel_stainless"),
         QStringLiteral("Stainless"),
         QStringLiteral("Metals"),
         QColor(0xB4, 0xBC, 0xC6),
         QColor(0xFF, 0xFF, 0xFF),
         0.80f,
         0.0f,
         7900.0},
        {QStringLiteral("al_anodized_blue"),
         QStringLiteral("Anod. Blue"),
         QStringLiteral("Metals"),
         QColor(0x2E, 0x6B, 0xB8),
         QColor(0x90, 0xC2, 0xFF),
         0.62f,
         0.0f,
         2700.0},
        {QStringLiteral("al_anodized_red"),
         QStringLiteral("Anod. Red"),
         QStringLiteral("Metals"),
         QColor(0xB8, 0x32, 0x32),
         QColor(0xF2, 0x99, 0x99),
         0.62f,
         0.0f,
         2700.0},
        {QStringLiteral("al_anodized_black"),
         QStringLiteral("Anod. Black"),
         QStringLiteral("Metals"),
         QColor(0x2D, 0x32, 0x3A),
         QColor(0x7A, 0x85, 0x94),
         0.55f,
         0.0f,
         2700.0},
        {QStringLiteral("brass_machined"),
         QStringLiteral("Brass"),
         QStringLiteral("Metals"),
         QColor(0xC9, 0xA4, 0x4B),
         QColor(0xFF, 0xF0, 0xB5),
         0.78f,
         0.0f,
         8500.0},
        {QStringLiteral("copper_polished"),
         QStringLiteral("Copper"),
         QStringLiteral("Metals"),
         QColor(0xC8, 0x75, 0x4B),
         QColor(0xFF, 0xD2, 0xB8),
         0.82f,
         0.0f,
         8960.0},
        {QStringLiteral("steel_carbon"),
         QStringLiteral("Carbon Steel"),
         QStringLiteral("Metals"),
         QColor(0x5A, 0x62, 0x6D),
         QColor(0xAE, 0xB6, 0xC2),
         0.50f,
         0.0f,
         7850.0},
        {QStringLiteral("pla_matte"),
         QStringLiteral("Matte PLA"),
         QStringLiteral("Plastics"),
         QColor(0xE6, 0xE8, 0xEC),
         QColor(0xFF, 0xFF, 0xFF),
         0.18f,
         0.0f,
         1240.0},
        {QStringLiteral("abs_orange"),
         QStringLiteral("ABS Orange"),
         QStringLiteral("Plastics"),
         QColor(0xE0, 0x6E, 0x2B),
         QColor(0xFF, 0xD6, 0xBD),
         0.32f,
         0.0f,
         1050.0},
        {QStringLiteral("acrylic_clear"),
         QStringLiteral("Clear Acrylic"),
         QStringLiteral("Plastics"),
         QColor(0xC5, 0xE2, 0xF5),
         QColor(0xFF, 0xFF, 0xFF),
         0.90f,
         0.68f,
         1180.0},
        {QStringLiteral("rubber_matte"),
         QStringLiteral("Matte Rubber"),
         QStringLiteral("Elastomers"),
         QColor(0x2A, 0x2D, 0x32),
         QColor(0x4A, 0x4F, 0x57),
         0.08f,
         0.0f,
         1150.0},
    };
    return list;
}

const AppearanceSwatchPanel::MaterialSwatch* AppearanceSwatchPanel::findPresetById(const QString& id)
{
    for (const auto& sw : presets()) {
        if (sw.id == id) {
            return &sw;
        }
    }
    return nullptr;
}

bool AppearanceSwatchPanel::applySwatchToObject(
    App::DocumentObject* obj,
    const MaterialSwatch& swatch,
    const std::string& faceSubElement
)
{
    if (!obj || !obj->getDocument()) {
        return false;
    }

    const App::Material mat = buildAppMaterial(swatch);
    const int faceIdx = faceSubElement.empty() ? -1 : parseFaceIndex(faceSubElement);

    // 1. Update visual ViewProvider ShapeAppearance when GUI is active
    if (Application::Instance) {
        if (Gui::Document* gdoc = Application::Instance->getDocument(obj->getDocument())) {
            if (auto* vp
                = dynamic_cast<ViewProviderGeometryObject*>(gdoc->getViewProvider(obj))) {
                if (faceIdx >= 0) {
                    std::vector<App::Material> mats = vp->ShapeAppearance.getValues();
                    if (mats.empty()) {
                        mats.emplace_back(App::Material::DEFAULT);
                    }
                    const App::Material baseMat = mats.front();
                    if (static_cast<int>(mats.size()) <= faceIdx) {
                        mats.resize(static_cast<size_t>(faceIdx + 1), baseMat);
                    }
                    mats[static_cast<size_t>(faceIdx)] = mat;
                    vp->ShapeAppearance.setValues(mats);
                }
                else {
                    vp->ShapeAppearance.setValue(mat);
                    vp->Transparency.setValue(
                        static_cast<int>(std::round(swatch.transparency * 100.0f))
                    );
                }
            }
        }
    }

    // 2. For whole-body material assignment, sync engineering density for Mass Properties & QuickMeasureHud
    if (faceIdx < 0) {
        auto* densProp = dynamic_cast<App::PropertyFloat*>(
            obj->getPropertyByName("ModernDensityKgM3")
        );
        if (!densProp) {
            densProp = static_cast<App::PropertyFloat*>(obj->addDynamicProperty(
                "App::PropertyFloat",
                "ModernDensityKgM3",
                "Mass Properties",
                "Assigned material density (kg/m^3)"
            ));
        }
        if (densProp) {
            densProp->setValue(swatch.densityKgM3);
        }

        auto* matNameProp = dynamic_cast<App::PropertyString*>(
            obj->getPropertyByName("ModernMaterialName")
        );
        if (!matNameProp) {
            matNameProp = static_cast<App::PropertyString*>(obj->addDynamicProperty(
                "App::PropertyString",
                "ModernMaterialName",
                "Mass Properties",
                "Assigned material swatch label"
            ));
        }
        if (matNameProp) {
            matNameProp->setValue(swatch.name.toUtf8().constData());
        }
    }

    return true;
}

void AppearanceSwatchPanel::applyStudioLightingPreset(
    StudioPreset preset,
    View3DInventorViewer* viewer
)
{
    auto hView = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/View"
    );
    auto hLights = hView->GetGroup("LightSources");
    View3DInventorViewer* targetViewer = viewer ? viewer : resolveActiveViewer();

    switch (preset) {
        case StudioPreset::CleanStudio:
            hView->SetBool("Simple", false);
            hView->SetBool("Gradient", true);
            hView->SetBool("UseBackgroundColorMid", true);
            hView->SetUnsigned("BackgroundColor2", packRgbColor(0xD8, 0xE2, 0xEE));
            hView->SetUnsigned("BackgroundColor4", packRgbColor(0xF5, 0xF8, 0xFC));
            hView->SetUnsigned("BackgroundColor3", packRgbColor(0xC9, 0xD6, 0xE6));
            hLights->SetInt("HeadlightIntensity", 96);
            if (targetViewer) {
                targetViewer->setGradientBackground(View3DInventorViewer::Background::LinearGradient);
                targetViewer->setGradientBackgroundColor(
                    SbColor(0.847f, 0.886f, 0.933f),
                    SbColor(0.788f, 0.839f, 0.902f),
                    SbColor(0.961f, 0.973f, 0.988f)
                );
                targetViewer->setOverrideMode("Flat Lines");
            }
            break;
        case StudioPreset::TechnicalShaded:
            hView->SetBool("Simple", false);
            hView->SetBool("Gradient", true);
            hView->SetBool("UseBackgroundColorMid", true);
            hView->SetUnsigned("BackgroundColor2", packRgbColor(0x21, 0x29, 0x36));
            hView->SetUnsigned("BackgroundColor4", packRgbColor(0x2E, 0x38, 0x48));
            hView->SetUnsigned("BackgroundColor3", packRgbColor(0x18, 0x1F, 0x2A));
            hLights->SetInt("HeadlightIntensity", 90);
            if (targetViewer) {
                targetViewer->setGradientBackground(View3DInventorViewer::Background::LinearGradient);
                targetViewer->setGradientBackgroundColor(
                    SbColor(0.129f, 0.161f, 0.212f),
                    SbColor(0.094f, 0.122f, 0.165f),
                    SbColor(0.180f, 0.220f, 0.282f)
                );
                targetViewer->setOverrideMode("Flat Lines");
            }
            break;
        case StudioPreset::HighContrastDraft:
            hView->SetBool("Simple", true);
            hView->SetBool("Gradient", false);
            hView->SetUnsigned("BackgroundColor", packRgbColor(0xFF, 0xFF, 0xFF));
            hLights->SetInt("HeadlightIntensity", 100);
            if (targetViewer) {
                targetViewer->setGradientBackground(View3DInventorViewer::Background::NoGradient);
                targetViewer->setBackgroundColor(QColor(0xFF, 0xFF, 0xFF));
                targetViewer->setOverrideMode("Flat Lines");
            }
            break;
    }
    if (targetViewer) {
        targetViewer->redraw();
    }
}

AppearanceSwatchPanel::AppearanceSwatchPanel(QWidget* parent)
    : QFrame(parent)
    , SelectionObserver(false)
    , m_selectedSwatchId(QStringLiteral("al_brushed"))
{
    setObjectName(QStringLiteral("AppearanceSwatchPanel"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFixedWidth(258);

    setStyleSheet(QStringLiteral(
        "QFrame#AppearanceSwatchPanel {"
        "  background: rgba(248, 250, 252, 240);"
        "  border: 1px solid rgba(15, 23, 42, 42);"
        "  border-radius: 10px;"
        "}"
        "QLabel#appearanceTitle {"
        "  color: #0F172A; font-size: 12px; font-weight: 700;"
        "}"
        "QLabel#appearanceSection {"
        "  color: #475569; font-size: 10px; font-weight: 700;"
        "}"
        "QLabel#appearanceStatus {"
        "  color: #475569; font-size: 10px;"
        "}"
        "QToolButton {"
        "  background: rgba(255, 255, 255, 210);"
        "  color: #1E293B;"
        "  border: 1px solid rgba(15, 23, 42, 30);"
        "  border-radius: 5px;"
        "  padding: 3px 6px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "}"
        "QToolButton:checked {"
        "  background: #2563EB; color: #FFFFFF; border-color: #1D4ED8;"
        "}"
        "QToolButton:hover:!checked {"
        "  background: rgba(37, 99, 235, 22);"
        "}"
        "QPushButton.swatchTile {"
        "  background: rgba(255, 255, 255, 225);"
        "  color: #1E293B;"
        "  border: 1px solid rgba(15, 23, 42, 28);"
        "  border-radius: 6px;"
        "  padding: 4px 5px;"
        "  font-size: 10px;"
        "  font-weight: 600;"
        "  text-align: left;"
        "}"
        "QPushButton.swatchTile:hover {"
        "  border-color: #2563EB;"
        "  background: rgba(239, 246, 255, 240);"
        "}"
        "QPushButton.swatchTile[active=\"true\"] {"
        "  border: 2px solid #2563EB;"
        "}"
    ));

    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(10, 8, 10, 8);
    root->setSpacing(6);

    // Header
    auto* header = new QHBoxLayout();
    header->setContentsMargins(0, 0, 0, 0);
    auto* title = new QLabel(tr("Appearances & Studio"), this);
    title->setObjectName(QStringLiteral("appearanceTitle"));
    header->addWidget(title, 1);

    auto* closeBtn = new QToolButton(this);
    closeBtn->setObjectName(QStringLiteral("appearanceCloseBtn"));
    closeBtn->setText(QStringLiteral("✕"));
    closeBtn->setCursor(Qt::PointingHandCursor);
    connect(closeBtn, &QToolButton::clicked, this, [this]() {
        setOpen(false);
        Q_EMIT closed();
    });
    header->addWidget(closeBtn);
    root->addLayout(header);

    // Studio Lighting Presets
    auto* lightSec = new QLabel(tr("STUDIO LIGHTING"), this);
    lightSec->setObjectName(QStringLiteral("appearanceSection"));
    root->addWidget(lightSec);

    auto* lightRow = new QHBoxLayout();
    lightRow->setSpacing(4);
    m_studioCleanBtn = new QToolButton(this);
    m_studioCleanBtn->setObjectName(QStringLiteral("lightingCleanStudioBtn"));
    m_studioCleanBtn->setText(tr("Studio"));
    m_studioCleanBtn->setCheckable(true);
    connect(m_studioCleanBtn, &QToolButton::clicked, this, [this]() {
        m_activePreset = StudioPreset::CleanStudio;
        applyStudioLightingPreset(m_activePreset);
        updateStudioButtons();
        Q_EMIT studioPresetChanged(m_activePreset);
    });

    m_studioTechBtn = new QToolButton(this);
    m_studioTechBtn->setObjectName(QStringLiteral("lightingTechnicalBtn"));
    m_studioTechBtn->setText(tr("Technical"));
    m_studioTechBtn->setCheckable(true);
    connect(m_studioTechBtn, &QToolButton::clicked, this, [this]() {
        m_activePreset = StudioPreset::TechnicalShaded;
        applyStudioLightingPreset(m_activePreset);
        updateStudioButtons();
        Q_EMIT studioPresetChanged(m_activePreset);
    });

    m_studioDraftBtn = new QToolButton(this);
    m_studioDraftBtn->setObjectName(QStringLiteral("lightingDraftBtn"));
    m_studioDraftBtn->setText(tr("Draft"));
    m_studioDraftBtn->setCheckable(true);
    connect(m_studioDraftBtn, &QToolButton::clicked, this, [this]() {
        m_activePreset = StudioPreset::HighContrastDraft;
        applyStudioLightingPreset(m_activePreset);
        updateStudioButtons();
        Q_EMIT studioPresetChanged(m_activePreset);
    });

    lightRow->addWidget(m_studioCleanBtn, 1);
    lightRow->addWidget(m_studioTechBtn, 1);
    lightRow->addWidget(m_studioDraftBtn, 1);
    root->addLayout(lightRow);

    // Target mode: Body + Density vs Face Paint Brush
    auto* modeRow = new QHBoxLayout();
    modeRow->setSpacing(4);
    m_bodyModeBtn = new QToolButton(this);
    m_bodyModeBtn->setObjectName(QStringLiteral("appearanceBodyModeBtn"));
    m_bodyModeBtn->setText(tr("Body + Density"));
    m_bodyModeBtn->setCheckable(true);
    connect(m_bodyModeBtn, &QToolButton::clicked, this, [this]() { setFaceBrushActive(false); });

    m_faceBrushBtn = new QToolButton(this);
    m_faceBrushBtn->setObjectName(QStringLiteral("appearanceFaceBrushBtn"));
    m_faceBrushBtn->setText(tr("Face Brush"));
    m_faceBrushBtn->setCheckable(true);
    connect(m_faceBrushBtn, &QToolButton::clicked, this, [this]() { setFaceBrushActive(true); });

    modeRow->addWidget(m_bodyModeBtn, 1);
    modeRow->addWidget(m_faceBrushBtn, 1);
    root->addLayout(modeRow);

    // Material Swatches Grid (2 columns x 6 rows = 12 crisp readable tiles)
    auto* matSec = new QLabel(tr("MATERIAL SWATCHES"), this);
    matSec->setObjectName(QStringLiteral("appearanceSection"));
    root->addWidget(matSec);

    auto* grid = new QGridLayout();
    grid->setHorizontalSpacing(4);
    grid->setVerticalSpacing(4);

    const auto& allSwatches = presets();
    for (int i = 0; i < static_cast<int>(allSwatches.size()); ++i) {
        const auto& sw = allSwatches[static_cast<size_t>(i)];
        auto* btn = new QPushButton(this);
        btn->setProperty("class", QStringLiteral("swatchTile"));
        btn->setObjectName(QStringLiteral("swatch_%1").arg(sw.id));
        btn->setCursor(Qt::PointingHandCursor);
        btn->setToolTip(
            tr("%1 (%2) — %3 kg/m³").arg(sw.name, sw.category).arg(static_cast<int>(sw.densityKgM3))
        );

        // Render clean circular color swatch icon
        QPixmap pm(14, 14);
        pm.fill(Qt::transparent);
        {
            QPainter p(&pm);
            p.setRenderHint(QPainter::Antialiasing, true);
            QColor fill = sw.diffuse;
            fill.setAlphaF(1.0 - sw.transparency * 0.55);
            p.setBrush(fill);
            p.setPen(QPen(QColor(15, 23, 42, 95), 1.0));
            p.drawEllipse(1, 1, 12, 12);
        }
        btn->setIcon(QIcon(pm));
        btn->setIconSize(QSize(14, 14));
        btn->setText(sw.name);

        const QString swatchId = sw.id;
        connect(btn, &QPushButton::clicked, this, [this, swatchId]() {
            m_selectedSwatchId = swatchId;
            if (const auto* target = findPresetById(swatchId)) {
                applySwatchToCurrentSelection(*target);
            }
            updateBrushVisualState();
        });
        m_swatchButtons.push_back(btn);
        grid->addWidget(btn, i / 2, i % 2);
    }
    root->addLayout(grid);

    m_statusLabel = new QLabel(tr("Select a body or turn on Face Brush, then click a swatch."), this);
    m_statusLabel->setObjectName(QStringLiteral("appearanceStatus"));
    m_statusLabel->setWordWrap(true);
    root->addWidget(m_statusLabel);

    updateStudioButtons();
    updateBrushVisualState();
    hide();
}

AppearanceSwatchPanel::~AppearanceSwatchPanel()
{
    detachSelection();
}

bool AppearanceSwatchPanel::isFaceBrushActive() const
{
    return m_faceBrushActive;
}

void AppearanceSwatchPanel::setFaceBrushActive(bool active)
{
    m_faceBrushActive = active;
    if (m_faceBrushActive && isOpen()) {
        attachSelection();
    }
    else {
        detachSelection();
    }
    updateBrushVisualState();
}

QString AppearanceSwatchPanel::selectedSwatchId() const
{
    return m_selectedSwatchId;
}

AppearanceSwatchPanel::StudioPreset AppearanceSwatchPanel::activeStudioPreset() const
{
    return m_activePreset;
}

void AppearanceSwatchPanel::setOpen(bool open)
{
    if (open) {
        show();
        raise();
        if (m_faceBrushActive) {
            attachSelection();
        }
    }
    else {
        detachSelection();
        hide();
    }
}

bool AppearanceSwatchPanel::isOpen() const
{
    return !isHidden();
}

void AppearanceSwatchPanel::updateGeometryInRect(const QRect& viewRect, int topOffsetPx)
{
    if (isHidden() || viewRect.isEmpty()) {
        return;
    }
    adjustSize();
    const int x = std::max(viewRect.left() + 8, viewRect.right() - width() - 12);
    const int y = viewRect.top() + std::max(12, topOffsetPx);
    move(x, y);
    raise();
}

void AppearanceSwatchPanel::updateStudioButtons()
{
    if (m_studioCleanBtn) {
        m_studioCleanBtn->setChecked(m_activePreset == StudioPreset::CleanStudio);
    }
    if (m_studioTechBtn) {
        m_studioTechBtn->setChecked(m_activePreset == StudioPreset::TechnicalShaded);
    }
    if (m_studioDraftBtn) {
        m_studioDraftBtn->setChecked(m_activePreset == StudioPreset::HighContrastDraft);
    }
}

void AppearanceSwatchPanel::updateBrushVisualState()
{
    if (m_bodyModeBtn) {
        m_bodyModeBtn->setChecked(!m_faceBrushActive);
    }
    if (m_faceBrushBtn) {
        m_faceBrushBtn->setChecked(m_faceBrushActive);
    }
    for (QPushButton* btn : m_swatchButtons) {
        if (!btn) {
            continue;
        }
        const bool isActive = (btn->objectName() == QStringLiteral("swatch_%1").arg(m_selectedSwatchId));
        btn->setProperty("active", isActive);
        btn->style()->unpolish(btn);
        btn->style()->polish(btn);
    }
}

void AppearanceSwatchPanel::applySwatchToCurrentSelection(const MaterialSwatch& swatch)
{
    App::Document* activeDoc = App::GetApplication().getActiveDocument();
    if (!activeDoc) {
        return;
    }

    const auto sels = Selection().getSelectionEx(
        activeDoc->getName(),
        App::DocumentObject::getClassTypeId(),
        ResolveMode::OldStyleElement
    );
    if (sels.empty()) {
        if (m_statusLabel) {
            m_statusLabel->setText(
                tr("Active swatch: %1 (%2 kg/m³). Select a body or face.")
                    .arg(swatch.name)
                    .arg(static_cast<int>(swatch.densityKgM3))
            );
        }
        return;
    }

    const std::string txn = tr("Apply Material: %1").arg(swatch.name).toStdString();
    activeDoc->openTransaction(txn.c_str());

    int appliedCount = 0;
    std::set<App::DocumentObject*> appliedWhole;
    for (const auto& sel : sels) {
        App::Document* selDoc = App::GetApplication().getDocument(sel.getDocName());
        App::DocumentObject* obj = selDoc ? selDoc->getObject(sel.getFeatName()) : nullptr;
        if (!obj) {
            continue;
        }
        if (m_faceBrushActive && !sel.getSubNames().empty()) {
            for (const std::string& sub : sel.getSubNames()) {
                if (applySwatchToObject(obj, swatch, sub)) {
                    ++appliedCount;
                }
            }
        }
        else if (appliedWhole.insert(obj).second) {
            if (applySwatchToObject(obj, swatch)) {
                ++appliedCount;
            }
        }
    }

    activeDoc->commitTransaction();

    if (m_statusLabel && appliedCount > 0) {
        m_statusLabel->setText(
            tr("Applied %1 (%2 kg/m³) to %3 %4.")
                .arg(swatch.name)
                .arg(static_cast<int>(swatch.densityKgM3))
                .arg(appliedCount)
                .arg(m_faceBrushActive ? tr("face(s)") : tr("object(s)"))
        );
    }
    if (appliedCount > 0) {
        Q_EMIT swatchApplied(swatch.id, appliedCount);
    }
}

void AppearanceSwatchPanel::onSelectionChanged(const SelectionChanges& msg)
{
    if (!m_faceBrushActive || !isOpen() || msg.Type != SelectionChanges::AddSelection) {
        return;
    }
    if (!msg.pDocName || !msg.pObjectName || !msg.pSubName) {
        return;
    }
    const std::string sub(msg.pSubName);
    if (sub.find("Face") == std::string::npos) {
        return;
    }
    const auto* sw = findPresetById(m_selectedSwatchId);
    if (!sw) {
        return;
    }
    App::Document* doc = App::GetApplication().getDocument(msg.pDocName);
    App::DocumentObject* obj = doc ? doc->getObject(msg.pObjectName) : nullptr;
    if (!obj) {
        return;
    }
    if (auto* subObj = obj->getSubObject(msg.pSubName)) {
        obj = subObj;
    }
    doc->openTransaction("Paint Face Appearance");
    if (applySwatchToObject(obj, *sw, sub)) {
        doc->commitTransaction();
        if (m_statusLabel) {
            m_statusLabel->setText(tr("Painted %1 with %2.").arg(QString::fromUtf8(msg.pSubName), sw->name));
        }
        Q_EMIT swatchApplied(sw->id, 1);
    }
    else {
        doc->abortTransaction();
    }
}

}  // namespace Gui
