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

#include <QColor>
#include <QFrame>
#include <QString>

#include <FCGlobal.h>
#include <Gui/Selection/Selection.h>

class QLabel;
class QPushButton;
class QToolButton;
class QWidget;

namespace App
{
class DocumentObject;
}

namespace Gui
{

class View3DInventorViewer;

/**
 * Collapsible light-frost Quick Appearance & Material Swatch drawer with
 * 1-click Studio Lighting Presets and per-face Paint Brush mode.
 *
 * Applying a swatch updates the object's standard `ShapeAppearance` (diffuse,
 * specular, shininess, transparency) AND sets `ModernDensityKgM3` so Phase 6
 * Mass Properties and QuickMeasureHud automatically recalculate part mass.
 */
class GuiExport AppearanceSwatchPanel: public QFrame, public SelectionObserver
{
    Q_OBJECT

public:
    enum class StudioPreset
    {
        CleanStudio,
        TechnicalShaded,
        HighContrastDraft
    };

    struct MaterialSwatch
    {
        QString id;
        QString name;
        QString category;
        QColor diffuse;
        QColor specular;
        float shininess {0.5f};
        float transparency {0.0f};  // 0.0 (opaque) .. 1.0 (fully transparent)
        double densityKgM3 {2700.0};
    };

    explicit AppearanceSwatchPanel(QWidget* parent = nullptr);
    ~AppearanceSwatchPanel() override;

    /// Curated realistic engineering material swatches (Metals, Plastics, Elastomers).
    static const std::vector<MaterialSwatch>& presets();
    static const MaterialSwatch* findPresetById(const QString& id);

    /// Apply swatch appearance + engineering density to an object (or single "FaceN" when faceSubElement is set).
    static bool applySwatchToObject(
        App::DocumentObject* obj,
        const MaterialSwatch& swatch,
        const std::string& faceSubElement = {}
    );

    /// Apply a 1-click Studio Lighting & Viewport background preset.
    static void applyStudioLightingPreset(
        StudioPreset preset,
        View3DInventorViewer* viewer = nullptr
    );

    bool isFaceBrushActive() const;
    void setFaceBrushActive(bool active);
    QString selectedSwatchId() const;
    StudioPreset activeStudioPreset() const;

    void setOpen(bool open);
    bool isOpen() const;
    void updateGeometryInRect(const QRect& viewRect, int topOffsetPx = 50);

Q_SIGNALS:
    void swatchApplied(const QString& swatchId, int objectCount);
    void studioPresetChanged(Gui::AppearanceSwatchPanel::StudioPreset preset);
    void closed();

protected:
    void onSelectionChanged(const SelectionChanges& msg) override;

private:
    void applySwatchToCurrentSelection(const MaterialSwatch& swatch);
    void updateBrushVisualState();
    void updateStudioButtons();

    QToolButton* m_studioCleanBtn {nullptr};
    QToolButton* m_studioTechBtn {nullptr};
    QToolButton* m_studioDraftBtn {nullptr};
    QToolButton* m_bodyModeBtn {nullptr};
    QToolButton* m_faceBrushBtn {nullptr};
    QLabel* m_statusLabel {nullptr};
    std::vector<QPushButton*> m_swatchButtons;

    QString m_selectedSwatchId;
    bool m_faceBrushActive {false};
    StudioPreset m_activePreset {StudioPreset::TechnicalShaded};
};

}  // namespace Gui
