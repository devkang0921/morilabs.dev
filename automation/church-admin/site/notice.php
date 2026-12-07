<?php 
		$noticeData = $db->select("SELECT `notice`, `notice_content` FROM `data` WHERE `uid` LIKE 'notice'")[0]; 
		
		if ($noticeData['notice'] == 'Y'): 
				$popups = json_decode($noticeData['notice_content'], true) ?? [];
				$activeImages = [];
				$today = date('Y-m-d');

				foreach ($popups as $key => $popup) {
						if (isset($popup['use']) && $popup['use'] == 'Y') {
								$startDate = $popup['start_date'] ?? '';
								$endDate   = $popup['end_date']   ?? '';
								$imgUrl    = $popup['image_url']  ?? '';
								$isValidDate = true;

								if (!empty($startDate) && $today < $startDate) $isValidDate = false;
								if (!empty($endDate)   && $today > $endDate)   $isValidDate = false;
								if ($isValidDate && !empty($imgUrl)) $activeImages[] = $imgUrl;
						}
				}

				if (count($activeImages) > 0):
?>
<style>
/* Image notices must not inherit the fixed height of text/content modals. */
#modal-notice .modal-dialog { margin-left: auto; margin-right: auto; }
#modal-notice .modal-body { height: auto; min-height: 0; flex: none; }
#modal-notice .notice-img { width: 100%; height: auto; display: block; }
</style>
<div class="modal fade" id="modal-notice" tabindex="-1" aria-hidden="true" style="z-index:1055;">
		<div class="modal-dialog modal-dialog-centered modal-md" style="max-height: 95vh;">
				<div class="modal-content border-0 rounded-0 overflow-hidden" style="display:flex; flex-direction:column;">

						<div class="modal-body p-0 position-relative" style="background:#fff; z-index:1;">

								<div id="nc-track-wrapper" style="overflow:hidden; width:100%;">
										<div id="nc-track" style="display:flex; transition:transform .4s ease; will-change:transform; align-items:flex-start;">
												<?php foreach ($activeImages as $img): ?>
														<div style="flex:0 0 100%; width:100%;">
																<img src="<?= htmlspecialchars($img) ?>" alt="Popup Notice" class="notice-img"
																		 style="width:100%; height:auto; display:block;">
														</div>
												<?php endforeach; ?>
										</div>
								</div>

								<?php if (count($activeImages) > 1): ?>
										<button id="nc-prev" aria-label="이전"
												style="position:absolute;top:50%;left:10px;transform:translateY(-50%);
															 background:rgba(0,0,0,.45);border:none;color:#fff;
															 width:36px;height:36px;border-radius:50%;font-size:18px;
															 cursor:pointer;z-index:20;line-height:1;display:flex;align-items:center;justify-content:center;">‹</button>
										<button id="nc-next" aria-label="다음"
												style="position:absolute;top:50%;right:10px;transform:translateY(-50%);
															 background:rgba(0,0,0,.45);border:none;color:#fff;
															 width:36px;height:36px;border-radius:50%;font-size:18px;
															 cursor:pointer;z-index:20;line-height:1;display:flex;align-items:center;justify-content:center;">›</button>

										<div id="nc-countdown"
												 style="position:absolute;top:10px;right:10px;width:32px;height:32px;z-index:20;pointer-events:none;">
												<svg viewBox="0 0 32 32" style="transform:rotate(-90deg);">
														<circle cx="16" cy="16" r="13" fill="none" stroke="rgba(0,0,0,.15)" stroke-width="3"/>
														<circle id="nc-ring" cx="16" cy="16" r="13" fill="none"
																		stroke="#666" stroke-width="3"
																		stroke-dasharray="81.68" stroke-dashoffset="0"
																		style="transition:stroke-dashoffset .1s linear;"/>
												</svg>
												<span id="nc-num"
															style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);
																		 color:#555;font-size:11px;font-weight:700;line-height:1;"></span>
										</div>

										<div id="nc-dots"
												 style="position:absolute;bottom:15px;left:50%;transform:translateX(-50%);
																display:flex;gap:6px;z-index:20;">
												<?php foreach ($activeImages as $i => $img): ?>
														<span data-idx="<?= $i ?>"
																	style="width:8px;height:8px;border-radius:50%;cursor:pointer;
																				 background:<?= $i === 0 ? '#333' : 'rgba(0,0,0,.2)' ?>;
																				 transition:background .3s;"></span>
												<?php endforeach; ?>
										</div>
								<?php endif; ?>
						</div>

						<div class="modal-footer d-flex justify-content-between border-top-0 bg-light py-2" style="position:relative; z-index:10; flex-shrink:0;">
								<div class="form-check text-start">
										<input class="form-check-input" type="checkbox" id="hideTodayCheckbox">
										<label class="form-check-label text-muted small" style="cursor:pointer;" for="hideTodayCheckbox">
												오늘 하루 보지 않기
										</label>
								</div>
								<button type="button" class="btn btn-secondary btn-sm" data-bs-dismiss="modal">닫기</button>
						</div>

				</div>
		</div>
</div>

<script>
document.addEventListener("DOMContentLoaded", function () {
		var modalEl = document.getElementById('modal-notice');
		if (!modalEl) return;

		function getCookie(n) {
				var v = document.cookie.match('(^|;) ?' + n + '=([^;]*)(;|$)');
				return v ? v[2] : null;
		}
		function setCookie(n, v, days) {
				var d = new Date();
				d.setTime(d.getTime() + days * 864e5);
				document.cookie = n + '=' + v + ';expires=' + d.toUTCString() + ';path=/';
		}

		if (getCookie('hideNotice')) return;

		var noticeModal = new bootstrap.Modal(modalEl);
		noticeModal.show();

		modalEl.addEventListener('hidden.bs.modal', function () {
				var cb = document.getElementById('hideTodayCheckbox');
				if (cb && cb.checked) setCookie('hideNotice', 'true', 1);
				if (typeof stopAuto === 'function') stopAuto(); 
		});

		/* ── 슬라이더 로직 ── */
		var total = <?= count($activeImages) ?>;
		if (total < 1) return;

		var trackWrapper = document.getElementById('nc-track-wrapper');
		var track  = document.getElementById('nc-track');
		var images = document.querySelectorAll('.notice-img');
		var dots   = document.querySelectorAll('#nc-dots span');
		var ring   = document.getElementById('nc-ring');
		var numEl  = document.getElementById('nc-num');
		var btnPrev = document.getElementById('nc-prev');
		var btnNext = document.getElementById('nc-next');
		
		var CIRCUMFERENCE = 81.68;          
		var INTERVAL_SEC  = 3;              
		var current = 0;
		var autoTimer = null, countTimer = null;
		var autoActive = true;
		var countRemain = INTERVAL_SEC;

		function updateHeight(idx) {
				if (!images[idx] || !trackWrapper) return;
				var img = images[idx];
				
				var setHeight = function() {
						if (idx !== current || !img.naturalWidth || !img.naturalHeight) return;
						var viewport = window.visualViewport;
						var vw = viewport ? viewport.width : window.innerWidth;
						var vh = viewport ? viewport.height : window.innerHeight;
						var dialog = modalEl.querySelector('.modal-dialog');
						var footer = modalEl.querySelector('.modal-footer');
						var ratio = img.naturalWidth / img.naturalHeight;
						var availableHeight = Math.max(1, vh - 64 - footer.getBoundingClientRect().height);
						var width = Math.min(500, vw - 32, availableHeight * ratio);
						dialog.style.width = width + 'px';
						trackWrapper.style.height = (width / ratio) + 'px';
				};
				
				if (img.complete) {
						setHeight();
				} else {
						img.addEventListener('load', setHeight, {once: true});
				}
		}

		window.addEventListener('resize', function() {
				updateHeight(current);
		});
		modalEl.addEventListener('shown.bs.modal', function() {
				updateHeight(current);
		});
		if (window.visualViewport) {
				window.visualViewport.addEventListener('resize', function() {
						updateHeight(current);
				});
		}

		function goTo(idx, byUser) {
				current = (idx + total) % total;
				track.style.transform = 'translateX(-' + (current * 100) + '%)';
				
				updateHeight(current);
				
				dots.forEach(function(d, i) {
						// 활성화된 점은 진한 회색, 나머지는 연한 회색
						d.style.background = i === current ? '#333' : 'rgba(0,0,0,.2)';
				});
				
				if (byUser) {
						stopAuto();
						autoActive = false;
						if (ring) ring.parentElement.style.display = 'none'; 
						if (numEl) numEl.style.display = 'none';
				} else {
						resetCountdown();
				}
		}

		function resetCountdown() {
				if (!autoActive) return;
				countRemain = INTERVAL_SEC;
				updateRing(INTERVAL_SEC);
				clearInterval(countTimer);
				countTimer = setInterval(function () {
						countRemain -= 0.1;
						if (countRemain < 0) countRemain = 0;
						updateRing(countRemain);
				}, 100);
		}

		function updateRing(sec) {
				if (!ring || !numEl) return;
				var ratio   = sec / INTERVAL_SEC;
				var offset  = CIRCUMFERENCE * (1 - ratio);
				ring.style.strokeDashoffset = offset;
				numEl.textContent = Math.ceil(sec);
		}

		function startAuto() {
				if (total < 2) return;
				clearInterval(autoTimer);
				autoTimer = setInterval(function () {
						goTo(current + 1, false);
				}, INTERVAL_SEC * 1000);
				resetCountdown();
		}

		function stopAuto() {
				clearInterval(autoTimer);
				clearInterval(countTimer);
		}

		if (btnPrev) {
				btnPrev.addEventListener('click', function (e) { 
						e.preventDefault(); 
						goTo(current - 1, true); 
				});
		}
		if (btnNext) {
				btnNext.addEventListener('click', function (e) { 
						e.preventDefault(); 
						goTo(current + 1, true); 
				});
		}

		dots.forEach(function (d) {
				d.addEventListener('click', function () { 
						goTo(parseInt(this.dataset.idx), true); 
				});
		});

		var startX = 0;
		var endX = 0;

		track.addEventListener('touchstart', function(e) {
				startX = e.changedTouches[0].screenX;
		}, {passive: true});

		track.addEventListener('touchmove', function(e) {
				endX = e.changedTouches[0].screenX;
		}, {passive: true});

		track.addEventListener('touchend', function(e) {
				if (startX === 0) return;
				endX = e.changedTouches[0].screenX;
				
				var diffX = startX - endX;
				
				if (Math.abs(diffX) > 50) {
						if (diffX > 0) goTo(current + 1, true);
						else goTo(current - 1, true);
				}
				startX = 0;
				endX = 0;
		});

		// 모달이 완전히 표시된 후 높이 측정 및 슬라이드 시작
		modalEl.addEventListener('shown.bs.modal', function () {
				goTo(0, false);
				startAuto();
		});
});
</script>
<?php
				endif;
		endif;
?>