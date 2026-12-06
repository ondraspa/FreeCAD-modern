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

#include <cmath>
#include <memory>
#include <numbers>
#include <vector>

#include <QApplication>
#include <QPointer>

#include <Base/Matrix.h>
#include <Gui/Application.h>
#include <Gui/Document.h>
#include <Gui/MDIView.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Sketcher/App/Constraint.h>
#include <Mod/Sketcher/App/GeometryFacade.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "DrawSketchHandler.h"
#include "SketchPatternPill.h"
#include "Utils.h"
#include "ViewProviderSketch.h"

namespace SketcherGui
{

/**
 * Interactive Sketcher Circular (Polar) Pattern handler with live Coin3D ghost preview,
 * click-to-place center point (defaulting to sketch origin), and light translucent floating pill
 * (Count, Total Angle, Equal Spacing, Flip CW/CCW, Auto-Constrain).
 */
class DrawSketchHandlerCircularPattern: public DrawSketchHandler
{
    Q_DECLARE_TR_FUNCTIONS(SketcherGui::DrawSketchHandlerCircularPattern)

public:
    explicit DrawSketchHandlerCircularPattern(
        std::vector<int> sourceGeoIds,
        Base::Vector2d center = Base::Vector2d(0.0, 0.0)
    )
        : m_sourceGeoIds(std::move(sourceGeoIds))
        , m_center(center)
    {}

    ~DrawSketchHandlerCircularPattern() override
    {
        destroyPill();
    }

    /// Pure geometry helper: returns newly allocated rotated copies for instances 1..count-1.
    static std::vector<std::unique_ptr<Part::Geometry>> buildPatternCopies(
        const Sketcher::SketchObject* sketch,
        const std::vector<int>& sourceGeoIds,
        int count,
        double totalAngleDeg,
        bool equalSpacing,
        bool flipped,
        const Base::Vector2d& center
    )
    {
        std::vector<std::unique_ptr<Part::Geometry>> out;
        if (!sketch || sourceGeoIds.empty() || count < 2) {
            return out;
        }
        const double sign = flipped ? -1.0 : 1.0;
        double stepDeg = totalAngleDeg;
        if (equalSpacing) {
            if (std::abs(totalAngleDeg - 360.0) < 1e-4) {
                stepDeg = 360.0 / static_cast<double>(count);
            }
            else {
                stepDeg = totalAngleDeg / static_cast<double>(count - 1);
            }
        }
        const double stepRad = sign * stepDeg * std::numbers::pi / 180.0;

        for (int inst = 1; inst < count; ++inst) {
            Base::Matrix4D mat;
            mat.move(-center.x, -center.y, 0.0);
            mat.rotZ(stepRad * inst);
            mat.move(center.x, center.y, 0.0);
            for (int geoId : sourceGeoIds) {
                const Part::Geometry* src = sketch->getGeometry(geoId);
                if (!src) {
                    continue;
                }
                std::unique_ptr<Part::Geometry> copy(src->copy());
                copy->transform(mat);
                out.push_back(std::move(copy));
            }
        }
        return out;
    }

    void mouseMove(SnapManager::SnapHandle snapHandle) override
    {
        Q_UNUSED(snapHandle);
    }

    bool pressButton(Base::Vector2d onSketchPos) override
    {
        m_center = onSketchPos;
        if (m_pill) {
            m_pill->setCenterHint(m_center.x, m_center.y);
        }
        updateGhostPreview();
        return true;
    }

    bool releaseButton(Base::Vector2d onSketchPos) override
    {
        Q_UNUSED(onSketchPos);
        return true;
    }

    void applyPattern()
    {
        if (!sketchgui || !sketchgui->getSketchObject() || !m_pill) {
            return;
        }
        auto* sketch = sketchgui->getSketchObject();
        const int count = m_pill->count();
        const double totalAngle = m_pill->angleDeg();
        const bool equalSp = m_pill->isEqualSpacing();
        const bool flipped = m_pill->isFlipped();
        const bool autoConstrain = m_pill->isAutoConstrain();

        auto copies = buildPatternCopies(
            sketch,
            m_sourceGeoIds,
            count,
            totalAngle,
            equalSp,
            flipped,
            m_center
        );
        if (copies.empty()) {
            quit();
            return;
        }

        openCommand(QT_TRANSLATE_NOOP("Command", "Circular sketch pattern"));
        const int firstNewGeoId = sketch->getHighestCurveIndex() + 1;
        std::vector<Part::Geometry*> rawGeos;
        rawGeos.reserve(copies.size());
        for (auto& g : copies) {
            rawGeos.push_back(g.get());
        }
        sketch->addGeometry(rawGeos);

        if (autoConstrain) {
            std::vector<Sketcher::Constraint*> constraints;
            const std::size_t perInst = m_sourceGeoIds.size();
            for (int inst = 1; inst < count; ++inst) {
                for (std::size_t k = 0; k < perInst; ++k) {
                    const int srcId = m_sourceGeoIds[k];
                    const int dstId = firstNewGeoId + static_cast<int>((inst - 1) * perInst + k);
                    const Part::Geometry* src = sketch->getGeometry(srcId);
                    if (src
                        && (src->is<Part::GeomLineSegment>() || src->is<Part::GeomCircle>()
                            || src->is<Part::GeomArcOfCircle>())) {
                        auto* eq = new Sketcher::Constraint();
                        eq->Type = Sketcher::Equal;
                        eq->First = srcId;
                        eq->Second = dstId;
                        constraints.push_back(eq);
                    }
                }
            }
            if (!constraints.empty()) {
                sketch->addConstraints(constraints);
                for (auto* c : constraints) {
                    delete c;
                }
            }
        }

        commitCommand();
        tryAutoRecomputeIfNotSolve(sketch);
        quit();
    }

private:
    void activated() override
    {
        if (!sketchgui) {
            return;
        }
        Gui::Document* gdoc = Gui::Application::Instance ? Gui::Application::Instance->activeDocument() : nullptr;
        Gui::MDIView* mdi = gdoc ? gdoc->getActiveView() : nullptr;
        QWidget* host = nullptr;
        if (mdi && mdi->isDerivedFrom<Gui::View3DInventor>()) {
            host = static_cast<Gui::View3DInventor*>(mdi)->getViewer();
        }
        m_pill = new SketchPatternPill(SketchPatternPill::Mode::Circular, host);
        m_pill->setCenterHint(m_center.x, m_center.y);
        QObject::connect(m_pill, &SketchPatternPill::parametersChanged, [this]() {
            updateGhostPreview();
        });
        QObject::connect(m_pill, &SketchPatternPill::applyRequested, [this]() {
            applyPattern();
        });
        QObject::connect(m_pill, &SketchPatternPill::cancelRequested, [this]() { quit(); });
        m_pill->show();
        m_pill->updateGeometryInParent();
        updateGhostPreview();
    }

    void deactivated() override
    {
        resetPositionText();
        clearEdit();
        destroyPill();
    }

    void destroyPill()
    {
        if (m_pill) {
            m_pill->hide();
            m_pill->deleteLater();
            m_pill = nullptr;
        }
    }

    void updateGhostPreview()
    {
        if (!sketchgui || !sketchgui->getSketchObject() || !m_pill) {
            return;
        }
        auto copies = buildPatternCopies(
            sketchgui->getSketchObject(),
            m_sourceGeoIds,
            m_pill->count(),
            m_pill->angleDeg(),
            m_pill->isEqualSpacing(),
            m_pill->isFlipped(),
            m_center
        );
        std::vector<Part::Geometry*> rawGeos;
        rawGeos.reserve(copies.size());
        for (auto& g : copies) {
            rawGeos.push_back(g.get());
        }
        drawEdit(rawGeos);
        drawEditMarkers({m_center}, 2);
    }

    QString getCrosshairCursorSVGName() const override
    {
        return QStringLiteral("Sketcher_Pointer_Create_Circle");
    }

    std::vector<int> m_sourceGeoIds;
    Base::Vector2d m_center {0.0, 0.0};
    QPointer<SketchPatternPill> m_pill;
};

}  // namespace SketcherGui
