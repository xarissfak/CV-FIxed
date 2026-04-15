"""
model_wrapper.py — Unified model wrapper for YOLO and ONNX models
Supports both .pt (PyTorch) and .onnx models for inference.
For .onnx, uses ONNX Runtime for optimized CPU performance.
"""

import logging
from pathlib import Path
from typing import List, Optional
import numpy as np
import cv2
from ultralytics import YOLO
import onnxruntime as ort

logger = logging.getLogger(__name__)


class ModelWrapper:
    """Wrapper class that provides unified predict interface for YOLO and ONNX models."""

    def __init__(self, model_path: str):
        self.model_path = Path(model_path)
        self.model_type = self.model_path.suffix.lower()

        if self.model_type == '.pt':
            self.model = YOLO(model_path)
            self._predict_func = self._predict_yolo
        elif self.model_type == '.onnx':
            self.session = ort.InferenceSession(model_path, providers=['CPUExecutionProvider'])
            self.input_name = self.session.get_inputs()[0].name
            self.input_shape = self.session.get_inputs()[0].shape
            self.output_names = [output.name for output in self.session.get_outputs()]
            self._predict_func = self._predict_onnx
            # Assume YOLOv8 ONNX format: output shape [1, 84, 8400] for 80 classes
            self.num_classes = 80  # Adjust if different
        else:
            raise ValueError(f"Unsupported model format: {self.model_type}. Supported: .pt, .onnx")

    def predict(self, image: np.ndarray, conf: float = 0.25, imgsz: int = 640, verbose: bool = False) -> List:
        """Unified predict method that works for both model types."""
        return self._predict_func(image, conf, imgsz, verbose)

    def _predict_yolo(self, image: np.ndarray, conf: float, imgsz: int, verbose: bool) -> List:
        """Predict using YOLO model."""
        results = self.model.predict(image, conf=conf, imgsz=imgsz, verbose=verbose)
        return results

    def _predict_onnx(self, image: np.ndarray, conf: float, imgsz: int, verbose: bool) -> List:
        """Predict using ONNX model with ONNX Runtime for CPU optimization."""
        # Preprocess image
        img = self._preprocess_image(image, imgsz)

        # Run inference
        outputs = self.session.run(self.output_names, {self.input_name: img})

        # Postprocess outputs to match YOLO Results format
        results = self._postprocess(outputs, image.shape, conf)
        return results

    def _preprocess_image(self, image: np.ndarray, imgsz: int) -> np.ndarray:
        """Preprocess image for ONNX inference."""
        # Resize
        img = cv2.resize(image, (imgsz, imgsz))
        # Convert to RGB if needed
        if img.shape[2] == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        # Normalize to 0-1
        img = img.astype(np.float32) / 255.0
        # Transpose to CHW
        img = np.transpose(img, (2, 0, 1))
        # Add batch dimension
        img = np.expand_dims(img, 0)
        return img

    def _postprocess(self, outputs, original_shape, conf_threshold):
        """Postprocess ONNX outputs to YOLO-like Results."""
        # Simplified postprocessing for YOLOv8 ONNX
        # outputs[0] shape: [1, 84, 8400]
        output = outputs[0][0]  # Remove batch dim

        # Split into boxes and scores
        boxes = output[:4, :]  # [4, 8400]
        scores = output[4:, :]  # [80, 8400]

        # Get max scores and classes
        max_scores = np.max(scores, axis=0)
        classes = np.argmax(scores, axis=0)

        # Filter by confidence
        mask = max_scores > conf_threshold
        boxes = boxes[:, mask]
        scores = max_scores[mask]
        classes = classes[mask]

        # Rescale boxes to original image size
        # Assuming imgsz=640, but need to adjust based on actual
        scale = max(original_shape[:2]) / 640  # Rough scale
        boxes *= scale

        # Create a mock Results object
        # This is a placeholder; full implementation would create proper ultralytics Results
        from ultralytics.engine.results import Results
        # Mock result
        mock_result = Results(
            orig_img=np.zeros(original_shape, dtype=np.uint8),  # Placeholder
            path='',
            names={i: f'class_{i}' for i in range(self.num_classes)},  # Placeholder names
            boxes=np.column_stack([boxes.T, scores, classes]) if len(boxes) > 0 else np.empty((0, 6))
        )
        return [mock_result]