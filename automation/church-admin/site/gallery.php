<?php	 include("default/header.php")?>
<script src="https://cdnjs.cloudflare.com/ajax/libs/jquery.isotope/3.0.6/isotope.pkgd.min.js" integrity="sha512-Zq2BOxyhvnRFXu0+WE6ojpZLOU2jdnqbrM1hmVdGzyeCa1DgM3X5Q4A/Is9xA1IkbUeDd7755dNNI/PzSf2Pew==" crossorigin="anonymous" referrerpolicy="no-referrer"></script>

<script src="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/lightgallery.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/css/lightgallery.min.css">
<script src="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/plugins/zoom/lg-zoom.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/css/lg-zoom.css">
<script src="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/plugins/thumbnail/lg-thumbnail.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/css/lg-thumbnail.css">
<script src="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/plugins/rotate/lg-rotate.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/lightgallery@2.8.2/css/lg-rotate.css">

<style>
	.gallery #lightgallery.portfolioContainer { visibility: visible; }
	.hero-agency{
		min-height: 350px;
	}
</style>
<main>
	<!--hero start-->
	<section class="jarallax py-9 hero-agency" data-jarallax data-speed="0.4">
		<img class="jarallax-img" src="./assets/images/custom/gallery.jpg" alt="agency" />
		<div class="position-absolute start-0 end-0">
				<div class="container">
					<div class="row">
							<div class="col-xl-5 col-lg-7 col-12" data-cue="zoomIn">
								<div class="text-center text-lg-start">
										<div class="mb-4 text-white-stable">
											<small class="text-uppercase ls-lg">Gallery</small>
											<h1 class="mb-3 mt-3 display-4 text-white-stable">더 교회 갤러리</h1>
											<p class="lead mb-0">더 교회의 사진들을 보실 수 있습니다</p>
										</div>

										<!-- <a href="#!" class="btn btn-outline-primary">Start project</a> -->
								</div>
							</div>
					</div>
				</div>
		</div>
	</section>
	<!--hero end-->
	<!--gallery start-->
	<?php
	require_once __DIR__ . '/DKEngine/page-images-public.php';
	$galleryRow = $db->select("SELECT `content` FROM `data` WHERE `uid` = 'notice'")[0] ?? [];
	$galleryContent = $galleryRow['content'] ?? '';
	$galleryTabs = [];
	$activeGalleryId = null;
	foreach (church_gallery_tabs($galleryContent) as $tab) {
		$id = $tab['id'];
		$items = church_page_image_items($galleryContent, $id);
		$galleryTabs[] = [
			'id' => $id,
			'label' => htmlspecialchars($tab['label'], ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'),
			'tag' => htmlspecialchars(CHURCH_GALLERY_TAGS[$id] ?? $id, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'),
			'items' => $items,
		];
		if ($activeGalleryId === null && $items) {
			$activeGalleryId = $id;
		}
	}
	$galleryEmpty = $activeGalleryId === null;
	$activeGalleryId = $activeGalleryId ?? ($galleryTabs[0]['id'] ?? null);
	?>
	<section class="gallery">
			<div class="container">
				<?php if ($galleryTabs): ?>
				<div class="row">
						<div class="col-lg-12 mt-4">
								<div class="text-center container-filter-wrapper">
										<button class="scroll-arrow left" onclick="scrollMenu('left')">&#10094;</button>
										<ul class="col container-filter portfolioFilte list-unstyled mb-0 mx-7" id="filter">
												<?php foreach ($galleryTabs as $tab): ?>
												<li><a class="categories<?= $tab['id'] === $activeGalleryId ? ' active' : '' ?>"
													data-filter=".<?= $tab['tag'] ?>"
													data-empty="<?= $tab['items'] ? '0' : '1' ?>"><?= $tab['label'] ?></a></li>
												<?php endforeach; ?>
										</ul>
										<button class="scroll-arrow right" onclick="scrollMenu('right')">&#10095;</button>
								</div>
						</div>
				</div>

				<?php endif; ?>
				<p id="gallery-empty" class="text-center my-5" role="status"<?= $galleryEmpty ? '' : ' hidden' ?>>등록된 사진이 없습니다.</p>
				<?php if (!$galleryEmpty): ?>
					<div class="port portfolio-masonry mt-4">
							<div class="portfolioContainer row photo" id="lightgallery">
								<?php
                                foreach ($galleryTabs as $tab):
                                $tag = $tab['tag'];
                                foreach ($tab['items'] as $item) {
                                        $url = $item['image_url'];
                                        $path = htmlspecialchars($url, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
                                        $thumbnailPath = $path;
                                        if (strpos($url, '/assets/images/gallery/') === 0) {
                                            $name = basename(rawurldecode($url));
                                            $thumb = '/assets/images/gallery/thumbnail/thumb_' . $name;
                                            if (is_file(__DIR__ . $thumb)) $thumbnailPath = '/assets/images/gallery/thumbnail/thumb_' . rawurlencode($name);
                                        }
                                        echo '<div class="col-4 col-sm-3 p-1 ' . $tag . '">
														<div class="item-box">
																<a class="mfp-image" href="' . $path . '" data-src="' . $path . '" >
																		<img class="item-container img-fluid" src="'. $thumbnailPath . '" >
																		<div class="item-mask">
																				<div class="item-caption">

																				</div>
																		</div>
																</a>
														</div>
												</div>';
                                }
                                endforeach;
                                ?>

							</div>
					</div>
				<?php endif; ?>
			</div>
	</section>
	<!--gallery end-->
</main>
<script>
$(window).on('load', function() {
				var $container = $('.portfolioContainer');
				var $filter = $('#filter');

				if (!$filter.length) return;

				if ($container.length) {
					$container.isotope({
						filter: $filter.find('a.active').attr('data-filter'),
						layoutMode: 'masonry',
						animationOptions: {duration: 750, easing: 'linear'}
					});
				}

				$filter.find('a').click(function() {
								var selector = $(this).attr('data-filter');
								$filter.find('a').removeClass('active');
								$(this).addClass('active');
								$('#gallery-empty').prop('hidden', $(this).attr('data-empty') !== '1');
								if (!$container.length) return false;
								$container.isotope({
												filter: selector,
												animationOptions: {
																animationDuration: 750,
																easing: 'linear',
																queue: false,
												}
								});
								return false;
				});
});


	function scrollMenu(direction) {
			const menu = document.getElementById('filter');
			const scrollAmount = menu.clientWidth / 2;

			if (direction === 'left') {
					menu.scrollBy({
							top: 0,
							left: -scrollAmount,
							behavior: 'smooth'
					});
			} else {
					menu.scrollBy({
							top: 0,
							left: scrollAmount,
							behavior: 'smooth'
					});
			}
	}

const galleryElement = document.getElementById('lightgallery');
if (galleryElement) {
	lightGallery(galleryElement, {
			selector: '.mfp-image', // 썸네일 클릭 시 갤러리 시작
			speed: 500, // 전환 속도
			plugins: [lgZoom,lgThumbnail,lgRotate], // Zoom과 Slide 플러그인 활성화
			licenseKey: 'kdos-em2s-ddk-di9n', // 필요시 라이센스 키
			zoom: true, // 확대/축소 기능 활성화
			controls: true, // 이전/다음 버튼
			loop: true, // 끝에 도달하면 처음으로 돌아가도록 설정
			hideBarsDelay: 3000, // 제어 바 자동 숨김 시간
			download: false,
			mobileSettings:{controls: false, showCloseIcon: true, download: false,}
	});
}
</script>
<?php	 include("default/footer.php")?>
