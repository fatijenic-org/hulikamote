VIOLATION LOG TO UPDATE

The dashboard offers 25 violations.

> ✅ Working
> 🟦 Can be improved
> ⚠️ Needs a fix or a check
> ❗ Needs work
> ❌ Not built, not tested or unknown

(The "Violation Log" tab reads this file. Edit it here, save it, and the page updates by itself.
 Format: "N. Name 🟦", then "scope: in" or "scope: out" (no line = not decided), "status:", "videos:" and a "todo:" list with "- " lines. "---------------" ends an item.)


Road and traffic rules

1. Counterflow 🟦
scope: in
status: okay but detection must be improved, only about 50% are being detected
videos: any traffic may flow particularly wmsu overpass
---------------
2. Restricted lane 🟦
scope: in
status: okay in detection so far

---------------
3. Illegal parking 🟦
scope: in
status: working but need improvement
videos: designated folder, 15m all violation 2

---------------
4. Pedestrian lane ⚠️
scope: in
status: to be fixed
videos: 15m all violation 2

---------------
5. Blocking the intersection ❌
scope: out
status: unknown

---------------
6. Illegal turn ⚠️
scope: in
status: to be verified
videos: 15m all violation 2
todo:
- consider fixing that auto markings detection
- maybe it should just rely on path instead of requiring zone
- need some improvement on the sensitivity

---------------
7. Illegal U-turn ❗
scope: in
status: not quite detecting, need vehicle path tracking

---------------
8. Swerving ❌
status: attempt to implement

---------------
9. Crossing a solid line 🟦
scope: in
status: working
videos: 15m all violation 2

---------------
10. Illegal loading ❌
scope: in
status: unknown, to be studied

---------------
11. Truck ban 🟦
scope: in
status: quite okay, double check only
---------------
12. Tricycle on the highway 🟦
scope: in
status: quite okay, double check only

---------------
13. Sidewalk driving ❌
scope: in
status: not yet tested

---------------
14. Double parking ❌
scope: in
status: to be verified and to be learned
videos: designated folder

---------------
15. Overtaking on the right ❌
scope: in
status: attempted to fix? to check

---------------
16. Red light ⚠️
scope: in
status: marking, but need to be optimized

---------------
17. Disregarding signs ⚠️
scope: in
status: must be finalized scope

---------------
18. Signal light ❌
status: not yet tested

---------------

**Rider and vehicle rules**
19. Overloading
scope: in
status: need to be improved and trained maybe

---------------
20. Passenger outside ⚠️
scope: in
status: attempted to improve, to check

---------------
21. No helmet ⚠️
scope: in
status: working
videos: designated folder, 15m all violation 2
todo:
- improve plate number reading, make sure within the bounding box
- improve no helmet click to enlarge, too small
- train more to reduce false positives

---------------
22. No plate ⚠️
scope: in
status: complicated but might be working

---------------
23. No seatbelt ⚠️
status: hard to test but trained

---------------
24. Missing side mirror ❗
scope: in
status: to be trained
videos: designated folder

---------------
25. Distracted driving (phone) ❌
status: unknown
