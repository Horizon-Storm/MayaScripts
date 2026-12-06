
# Look at selected objects, unlock and unhide the visibility attributes, and set them to be visible.

import maya.cmds as cmds


def unlock_visibility():
    selected_objects = cmds.ls(selection=True, long=True) or []

    for obj in selected_objects:
        visibility_attr = "%s.visibility" % obj
        if not cmds.attributeQuery("visibility", node=obj, exists=True):
            continue

        cmds.setAttr(visibility_attr, lock=False)
        cmds.setAttr(visibility_attr, keyable=True)
        cmds.setAttr(visibility_attr, 1)


unlock_visibility()

