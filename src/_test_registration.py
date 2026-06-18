"""Throwaway sanity test of registration math (no UI, no real data)."""
import numpy as np
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from registration import fit_similarity, apply_similarity, residuals, warp_image_into_target_frame

rng = np.random.default_rng(0)

# 1) round-trip: known transform should be recovered exactly from clean landmarks
true_scale = 2.13; true_rot = np.deg2rad(7.5); true_tx = 50; true_ty = -30
a = true_scale * np.exp(1j * true_rot); b = true_tx + 1j * true_ty
src = rng.uniform(0, 500, size=(8, 2))
z = src[:, 0] + 1j * src[:, 1]; w = a * z + b
dst = np.column_stack([w.real, w.imag])
t = fit_similarity(src, dst)
print(f"recovered scale={t.scale:.6f}  truth={true_scale:.6f}   "
      f"rot_deg={t.rotation_deg:.6f}  truth={np.degrees(true_rot):.6f}")
print(f"RMS residual: {np.sqrt((residuals(t, src, dst)**2).mean()):.2e} px")

# 2) noisy landmarks: residual should be ~ noise level
dst_n = dst + rng.normal(0, 0.7, dst.shape)
t2 = fit_similarity(src, dst_n)
print(f"with noise sigma=0.7px -> RMS residual: {np.sqrt((residuals(t2, src, dst_n)**2).mean()):.3f} px")

# 3) round-trip warp: warp identity image and check it lands back
img = np.zeros((100, 120)); img[40:60, 50:80] = 1.0
t_id = fit_similarity(np.array([[0,0],[1,0],[0,1]], float),
                      np.array([[0,0],[1,0],[0,1]], float))
warped = warp_image_into_target_frame(img, t_id, (100, 120))
print(f"identity warp max abs diff: {np.abs(warped - img).max():.2e}")

# 4) flip + similarity: define a known mirror+rotation, recover via flip_axis='x'
src_pts = np.array([[10, 10], [200, 30], [50, 180]], float)
W, H = 300, 300
src_flipped = src_pts.copy(); src_flipped[:, 0] = (W - 1) - src_flipped[:, 0]
z2 = src_flipped[:, 0] + 1j * src_flipped[:, 1]
w2 = a * z2 + b
dst_pts = np.column_stack([w2.real, w2.imag])
t3 = fit_similarity(src_pts, dst_pts, flip_axis='x', source_size=(W, H))
print(f"with x-flip recovered scale={t3.scale:.4f} rot_deg={t3.rotation_deg:.4f}   "
      f"RMS resid: {np.sqrt((residuals(t3, src_pts, dst_pts)**2).mean()):.2e}")
