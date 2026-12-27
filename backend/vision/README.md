Models that score review photos, to choose a trail's cover (app/services/photo_quality.py).
All run through OpenCV on the server.

| File | From | License |
|---|---|---|
| places365.onnx, categories_places365.txt | github.com/CSAILVision/places365 (ResNet18) | MIT, (c) 2017 Bolei Zhou and MIT CSAIL |
| nima.onnx | github.com/idealo/image-quality-assessment (MobileNet aesthetic) | Apache 2.0, (c) 2018 idealo internet GmbH |
| face_detection_yunet_2023mar.onnx | github.com/opencv/opencv_zoo | MIT, (c) 2020 Shiqi Yu |

places365.onnx and nima.onnx were converted from the published weights, which are
unchanged; a softmax was added to the first. SHA-256 of the originals:
resnet18_places365.pth.tar 2f4759217d470da2b803f8f66cd4488a066406b555a5fb95ee9a4663f9f05588,
weights_mobilenet_aesthetic_0.07.hdf5 e563ad91b3d47410e45f7238f07ab8f6abd1bd0c4b18a4b0af9c681a21a91cb2.
