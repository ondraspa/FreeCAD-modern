// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2023 Pierre-Louis Boyer
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/

/******************************************************************************
 *   SnapManager initially funded by the Open Toolchain Foundation            *
 ******************************************************************************/

#pragma once

#include <App/Application.h>

#include <Base/Tools2D.h>
#include <Base/Vector3D.h>

#include "MagneticSnapEngine.h"

namespace Part
{
class GeomLineSegment;
class GeomArcOfCircle;
class GeomCircle;
}  // namespace Part

namespace SketcherGui
{

class ViewProviderSketch;

class ViewProviderSketchSnapAttorney
{
private:
    static inline int getPreselectPoint(const ViewProviderSketch& vp);
    static inline int getPreselectCross(const ViewProviderSketch& vp);
    static inline int getPreselectCurve(const ViewProviderSketch& vp);
    static inline bool getActiveSegmentStartPoint(const ViewProviderSketch& vp, Base::Vector2d& out);
    static inline std::vector<Sketcher::GeoElementId> getDraggedElements(const ViewProviderSketch& vp);
    static inline void drawSnapFeedback(ViewProviderSketch& vp, const SnapResult& result);
    static inline void clearSnapFeedback(ViewProviderSketch& vp);

    friend class SnapManager;
};

/* This class is used to manage the overriding of mouse pointer coordinates in Sketcher
 *  (in Edit-Mode) depending on the situation. Those situations are in priority order :
 *  1 - Snap at angle: For tools like Slot, Arc, Line, Ellipse, this enables to constrain the angle
 * at steps of 5° (or customized angle). This is useful to make features at a certain angle (45° for
 * example) 2 - Snap to object: Magnetic 2D geometric snapping with sticky hysteresis onto endpoints,
 * origin, centers, midpoints, quadrants, intersections, edges, axes, and dynamic H/V guidelines.
 *  3 - Snap to grid: This snaps remaining unlocked coordinates on the grid.
 */
class SketcherGuiExport SnapManager
{

    /** @brief      Class for monitoring changes in parameters affecting Snapping
     *  @details
     *
     * This nested class is a helper responsible for attaching to the parameters relevant for
     * SnapManager, initialising the SnapManager to the current configuration
     * and handle in real time any change to their values.
     */
    class ParameterObserver: public ParameterGrp::ObserverType
    {
    public:
        explicit ParameterObserver(SnapManager& client);
        ~ParameterObserver() override;

        void subscribeToParameters();

        void unsubscribeToParameters();

        /** Observer for parameter group. */
        void OnChange(Base::Subject<const char*>& rCaller, const char* sReason) override;

    private:
        void initParameters();
        void updateSnapParameter(const std::string& parametername);
        void updateSnapToObjectParameter(const std::string& parametername);
        void updateSnapToGridParameter(const std::string& parametername);
        void updateSnapAngleParameter(const std::string& parametername);

        static ParameterGrp::handle getParameterGrpHandle();

    private:
        std::map<std::string, std::function<void(const std::string&)>> str2updatefunction;
        SnapManager& client;
    };

public:
    explicit SnapManager(ViewProviderSketch& vp);
    ~SnapManager();

    Base::Vector2d snap(Base::Vector2d inputPos, SnapType mask);
    bool snapAtAngle(Base::Vector2d inputPos, Base::Vector2d& snapPos);
    bool snapToObject(Base::Vector2d inputPos, Base::Vector2d& snapPos, SnapType mask);
    bool snapToGrid(Base::Vector2d inputPos, Base::Vector2d& snapPos);

    bool snapToLineMiddle(Base::Vector3d& pointToOverride, const Part::GeomLineSegment* line);
    bool snapToArcMiddle(Base::Vector3d& pointToOverride, const Part::GeomArcOfCircle* arc);
    bool snapToCircleQuadrant(Base::Vector3d& pointToOverride, const Part::GeomCircle* circle);
    bool snapToVertexAlignment(Base::Vector2d inputPos, Base::Vector2d& snapPos) const;

    void setAngleSnapping(bool enable, Base::Vector2d referencepoint);

    /// Returns the most recent snap evaluation (target geometry, guides, and marker).
    const SnapResult& getLastSnapResult() const
    {
        return lastSnapResult;
    }

    /// Resets sticky snap lock and removes any active Coin3D snap guide/marker visuals.
    void clearSnapFeedback();

    /// Pure, deterministic 2D magnetic snapping solver with sticky hysteresis (unit-testable).
    static SnapResult computeMagneticSnap(
        Base::Vector2d inputPos,
        SnapType mask,
        const SnapSceneSnapshot& snapshot,
        StickySnapState& stickyState
    );

    struct SnapHandle
    {
        SnapManager* mgr = nullptr;
        Base::Vector2d cursorPos;

        SnapHandle(SnapManager* m, const Base::Vector2d& cursorPos)
            : mgr(m)
            , cursorPos(cursorPos)
        {}

        Base::Vector2d compute(SnapType mask = SnapType::All);
    };

private:
    SnapSceneSnapshot buildSceneSnapshot() const;

    /// Reference to ViewProviderSketch in order to access the public and the Attorney Interface
    ViewProviderSketch& viewProvider;

    bool angleSnapRequested;
    bool snapRequested;
    bool snapToObjectsRequested;
    bool snapToGridRequested;

    Base::Vector2d referencePoint;
    double lastMouseAngle;

    double snapAngle;

    StickySnapState stickyState;
    SnapResult lastSnapResult;

    /// Observer to track all the needed parameters.
    std::unique_ptr<SnapManager::ParameterObserver> pObserver;
};


}  // namespace SketcherGui
