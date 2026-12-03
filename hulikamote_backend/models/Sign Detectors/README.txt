Put a trained road-sign detector here and the Live setup uses it at once (button "Find the signs on the picture").

  <name>.onnx               YOLO detector (the newest .onnx in this folder is used)
  <name>.onnx.classes.txt   one class name per line, in the model's class order

Class names that are used:
  bus_only, puv_only, motorcycle_only, bicycle_only, no_trucks, no_tricycles, no_motorcycles, no_u_turn
Add _back for a sign seen from behind (example: bus_only_back).

Details: engine/sign_finder.py
