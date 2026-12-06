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
 * Interactive Sketcher Linear Pattern handler with live Coin3D ghost preview
 * and light translucent floating pill (Count, Spacing, Angle, Flip, Auto-Constrain).
 */
class DrawSketchHandlerLinearPattern: public DrawSketchHandler
{
    Q_DECLARE_TR_FUNCTIONS(SketcherGui::DrawSketchHandlerLinearPattern)

public:
    explicit DrawSketchHandlerLinearPattern(std::vector<int> sourceGeoIds)
        : m_sourceGeoIds(std::move(sourceGeoIds))
    {}

    ~DrawSketchHandlerLinearPattern() override
    {
        destroyPill();
    }

    /// Pure geometry helper: returns newly allocated transformed copies for instances 1..count-1.
    static std::vector<std::unique_ptr<Part::Geometry>> buildPatternCopies(
        const Sketcher::SketchObject* sketch,
        const std::vector<int>& sourceGeoIds,
        int count,
        double spacingMm,
        double angleDeg,
        bool flipped
    )
    {
        std::vector<std::unique_ptr<Part::Geometry>> out;
        if (!sketch || sourceGeoIds.empty() || count < 2) {
            return out;
        }
        const double sign = flipped ? -1.0 : 1.0;
        const double rad = angleDeg * std::numbers::pi / 180.0;
        const double dx = sign * spacingMm * std::cos(rad);
        const double dy = sign * spacingMm * std::sin(rad);

        for (int inst = 1; inst < count; ++inst) {
            Base::Matrix4D mat;
            mat.move(dx * inst, dy * inst, 0.0);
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
        Q_UNUSED(onSketchPos);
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
        const double spacing = m_pill->spacingMm();
        const double angleDeg = m_pill->angleDeg();
        const bool flipped = m_pill->isFlipped();
        const bool autoConstrain = m_pill->isAutoConstrain();

        auto copies
            = buildPatternCopies(sketch, m_sourceGeoIds, count, spacing, angleDeg, flipped);
        if (copies.empty()) {
            quit();
            return;
        }

        openCommand(QT_TRANSLATE_NOOP("Command", "Linear sketch pattern"));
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
            // Add Equal constraints matching each patterned curve to its source curve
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
            // Add spacing constraint between anchor point of source[0] and instance 1
            if (perInst > 0) {
                const int src0 = m_sourceGeoIds[0];
                const int dst0 = firstNewGeoId;
                const Part::Geometry* g0 = sketch->getGeometry(src0);
                Sketcher::PointPos anchorPos = Sketcher::PointPos::start;
                if (g0 && (g0->is<Part::GeomCircle>() || g0->is<Part::GeomArcOfCircle>())) {
                    anchorPos = Sketcher::PointPos::mid;
                }
                const double normAng = std::fmod(std::abs(angleDeg), 180.0);
                auto* dist = new Sketcher::Constraint();
                if (normAng < 1e-3 || std::abs(normAng - 180.0) < 1e-3) {
                    dist->Type = Sketcher::DistanceX;
                }
                else if (std::abs(normAng - 90.0) < 1e-3) {
                    dist->Type = Sketcher::DistanceY;
                }
                else {
                    dist->Type = Sketcher::Distance;
                }
                dist->First = src0;
                dist->FirstPos = anchorPos;
                dist->Second = dst0;
                dist->SecondPos = anchorPos;
                dist->setValue(spacing);
                constraints.push_back(dist);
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
        m_pill = new SketchPatternPill(SketchPatternPill::Mode::Linear, host);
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
            m_pill->spacingMm(),
            m_pill->angleDeg(),
            m_pill->isFlipped()
        );
        std::vector<Part::Geometry*> rawGeos;
        rawGeos.reserve(copies.size());
        for (auto& g : copies) {
            rawGeos.push_back(g.get());
        }
        drawEdit(rawGeos);
    }

    QString getCrosshairCursorSVGName() const override
    {
        return QStringLiteral("Sketcher_Pointer_Create_Line");
    }

    std::vector<int> m_sourceGeoIds;
    QPointer<SketchPatternPill> m_pill;
};

}  // namespace SketcherGui
