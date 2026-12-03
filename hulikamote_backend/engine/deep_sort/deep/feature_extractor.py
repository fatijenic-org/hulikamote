
import torch
import torchvision.transforms as transforms
import numpy as np
import cv2
import logging
from .model import Net
# try:
#     from model import Net
# except:
#     from .model import Net
# from fastreid.config import get_cfg
# from fastreid.engine import DefaultTrainer
# from fastreid.utils.checkpoint import Checkpointer


class Extractor(object):
    def __init__(self, model_path, use_cuda=True):
        self.net = Net(reid=True)
        self.device = "cuda" if torch.cuda.is_available() and use_cuda else "cpu"
        state_dict = torch.load(model_path, map_location=lambda storage, loc: storage)[
            'net_dict']
        self.net.load_state_dict(state_dict)
        logger = logging.getLogger("root.tracker")
        logger.info("Loading weights from {}... Done!".format(model_path))
        self.net.to(self.device)
        # (width, height) each car crop is stretched to. 96x192 beat 64x128 in all 3 test splits (training_lab/experiments/reid/RESULTS.md).
        # Keep in sync with SIZE in training_lab/scripts/train_reid.py.
        self.size = (96, 192)
        self.norm = transforms.Compose([
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])
        # Normalisation done on the device for the whole batch at once (see __call__)
        self._mean = torch.tensor([0.485, 0.456, 0.406], device=self.device).view(1, 3, 1, 1)
        self._std = torch.tensor([0.229, 0.224, 0.225], device=self.device).view(1, 3, 1, 1)

    def _preprocess(self, im_crops):
        """
        TODO:
            1. to float with scale from 0 to 1
            2. resize to (64, 128) as Market1501 dataset did
            3. concatenate to a numpy array
            3. to torch Tensor
            4. normalize
        """
        def _resize(im, size):
            return cv2.resize(im.astype(np.float32)/255., size)

        im_batch = torch.cat([self.norm(_resize(im, self.size)).unsqueeze(
            0) for im in im_crops], dim=0).float()    # torch.Size([1, 3, 128, 64])
        return im_batch


    def __call__(self, im_crops):
        """Features of all car crops of a picture in one batch. The crops are resized on the CPU as small 8-bit pictures, sent to the GPU
        in one piece (4x less data than floats) and scaled + normalised there for the whole batch. Same maths as _preprocess (which is kept
        for reference), without one torchvision call per crop."""
        if len(im_crops) == 0:
            return np.zeros((0, 512), dtype=np.float32)
        batch = np.stack([cv2.resize(im, self.size) for im in im_crops])            # N x H x W x 3, uint8
        with torch.inference_mode():
            x = torch.from_numpy(batch).to(self.device, non_blocking=True)
            x = x.permute(0, 3, 1, 2).float().div_(255.0)
            x = (x - self._mean) / self._std
            features = self.net(x)
        return features.cpu().numpy()

# class FastReIDExtractor(object):
#     def __init__(self, model_config, model_path, use_cuda=True):
#         cfg = get_cfg()
#         cfg.merge_from_file(model_config)
#         cfg.MODEL.BACKBONE.PRETRAIN = False
#         self.net = DefaultTrainer.build_model(cfg)
#         self.device = "cuda" if torch.cuda.is_available() and use_cuda else "cpu"

#         Checkpointer(self.net).load(model_path)
#         logger = logging.getLogger("root.tracker")
#         logger.info("Loading weights from {}... Done!".format(model_path))
#         self.net.to(self.device)
#         self.net.eval()
#         height, width = cfg.INPUT.SIZE_TEST
#         self.size = (width, height)
#         self.norm = transforms.Compose([
#             transforms.ToTensor(),
#             transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
#         ])


#     def _preprocess(self, im_crops):
#         def _resize(im, size):
#             return cv2.resize(im.astype(np.float32)/255., size)

#         im_batch = torch.cat([self.norm(_resize(im, self.size)).unsqueeze(0) for im in im_crops], dim=0).float()
#         return im_batch


#     def __call__(self, im_crops):
#         im_batch = self._preprocess(im_crops)
#         with torch.no_grad():
#             im_batch = im_batch.to(self.device)
#             features = self.net(im_batch)
#         return features.cpu().numpy()


if __name__ == '__main__':
    img = cv2.imread("demo.jpg")[:, :, (2, 1, 0)]
    extr = Extractor("checkpoint/ckpt.t7")
    feature = extr(img)
    print(feature.shape)
