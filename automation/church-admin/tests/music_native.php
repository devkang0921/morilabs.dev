<?php
// Runs under admin_native.php using the existing isolated, in-memory native PHP harness.
$musicTrack = ['id'=>'cc0-test', 'label'=>'검증 음악', 'license'=>'CC0-1.0',
    'licenseUrl'=>'https://creativecommons.org/publicdomain/zero/1.0/', 'attributionRequired'=>false,
    'durationSeconds'=>30.25];
$musicCatalog = shorts_music_catalog([$musicTrack]);
check($musicCatalog[1]['durationSeconds'] === 30.25, 'verified music duration advertised');
foreach ([null, false, '30', -1, 0, INF, NAN, []] as $duration) {
    $row = $musicTrack; $row['durationSeconds'] = $duration;
    check(!isset(shorts_music_catalog([$row])[1]['durationSeconds']), 'invalid optional duration omitted');
}
foreach ([-28.5, -16, 0] as $loudness) {
    $row = $musicTrack; $row['loudnessDb'] = $loudness;
    $speech = $candidates; $speech[0]['speechLoudnessDb'] = $loudness;
    check(shorts_music_catalog([$row])[1]['loudnessDb'] === (float)$loudness, 'finite track LUFS projected');
    check(shorts_candidates($speech)[0]['speechLoudnessDb'] === (float)$loudness, 'finite speech LUFS projected');
}
foreach ([null, false, true, '-28.5', '-inf', INF, -INF, NAN, []] as $loudness) {
    $row = $musicTrack; $row['loudnessDb'] = $loudness;
    $speech = $candidates; $speech[0]['speechLoudnessDb'] = $loudness;
    check(!isset(shorts_music_catalog([$row])[1]['loudnessDb']), 'invalid or silent track measurement omitted');
    check(!isset(shorts_candidates($speech)[0]['speechLoudnessDb']), 'invalid or silent speech measurement omitted');
}
check(!isset(shorts_music_catalog([$musicTrack])[1]['loudnessDb']), 'legacy track has no invented measurement');
check(!isset(shorts_candidates($candidates)[0]['speechLoudnessDb']), 'legacy speech has no invented measurement');
$timedCandidates = $candidates;
$timedCandidates[0]['captions'] = [['start'=>0,'end'=>10,'text'=>'첫 말씀 다음 말씀']];
$timedCandidates[0]['timedCaptionsSource'] = $timedCandidates[0]['captions'];
$timedCandidates[0]['timedCaptions'] = [['start'=>0.2,'end'=>1.8,'text'=>'첫 말씀'],
    ['start'=>7,'end'=>9.5,'text'=>'다음 말씀']];
check(shorts_candidates($timedCandidates)[0]['timedCaptions'][1]['start'] === 7.0, 'observed caption clock projected');
$partialTiming = $timedCandidates;
array_pop($partialTiming[0]['timedCaptions']);
check(!isset(shorts_candidates($partialTiming)[0]['timedCaptions']), 'partial timing cannot replace complete source phrases');
check(shorts_candidates($partialTiming)[0]['captions'][0]['text'] === '첫 말씀 다음 말씀', 'fallback retains full source text');
$longTiming = $timedCandidates;
$longTiming[0]['durationSeconds'] = 120;
$longTiming[0]['captions'][0]['end'] = 120;
$longTiming[0]['timedCaptionsSource'] = $longTiming[0]['captions'];
$longTiming[0]['timedCaptions'][1]['start'] = 119;
$longTiming[0]['timedCaptions'][1]['end'] = 120;
check(shorts_candidates($longTiming)[0]['timedCaptions'][1]['end'] === 120.0, 'observed timing can reach 120 seconds');
$manualTiming = $timedCandidates;
$manualTiming[0]['captions'][0]['text'] = '수동 수정한 말씀';
check(!isset(shorts_candidates($manualTiming)[0]['timedCaptions']), 'manual source text invalidates stale speech observations');
$manualTiming = $timedCandidates;
$manualTiming[0]['captions'][0]['start'] = 1;
check(!isset(shorts_candidates($manualTiming)[0]['timedCaptions']), 'manual source timing invalidates stale speech observations');
$timedCandidates[0]['timedCaptions'][1]['text'] = '다른 말씀';
check(!isset(shorts_candidates($timedCandidates)[0]['timedCaptions']), 'mismatched timed text omitted');
$timedCandidates[0]['timedCaptions'] = [['start'=>0,'end'=>9999,'text'=>'첫 말씀 다음 말씀']];
check(!isset(shorts_candidates($timedCandidates)[0]['timedCaptions']), 'out of bounds timed page omitted');
$musicSelection = ['candidateId'=>'2','speed'=>'1.1','backgroundId'=>'forest','musicId'=>'cc0-test'];
check(shorts_selection($musicSelection, $musicCatalog)['musicStartSeconds'] === 0.0, 'missing music start defaults zero');
check(shorts_selection($musicSelection, $musicCatalog)['musicVolume'] === 0.25, 'missing volume defaults 0.25');
foreach ([0, 0.25, 0.625, 1, '0', '0.625', '1'] as $volume) {
    check(shorts_selection(array_merge($musicSelection, ['musicVolume'=>$volume]), $musicCatalog)['musicVolume'] === (float)$volume,
        'numeric music volume normalized and preserved including endpoints');
}
foreach ([null, false, true, [], '', 'bad', 'NaN', 'INF', INF, NAN, -0.001, 1.001] as $volume) {
    check(shorts_selection(array_merge($musicSelection, ['musicVolume'=>$volume]), $musicCatalog) === null,
        'invalid music volume rejected');
}
foreach ([0, 8.125, '8.125', 30.249] as $offset) {
    $input = array_merge($musicSelection, ['musicStartSeconds'=>$offset]);
    check(shorts_selection($input, $musicCatalog)['musicStartSeconds'] === (float)$offset, 'exact music offset preserved');
}
foreach ([null, false, true, [], '', 'bad', 'NaN', 'INF', INF, NAN, -0.001, 86400.001, 30.25, 31] as $offset) {
    check(shorts_selection(array_merge($musicSelection, ['musicStartSeconds'=>$offset]), $musicCatalog) === null,
        'invalid or out-of-track music offset rejected');
}
foreach ([null, [], 'unknown', '../cc0-test'] as $id) {
    check(shorts_selection(array_merge($musicSelection, ['musicId'=>$id]), $musicCatalog) === null, 'invalid music id rejected');
}
$noMusic = array_merge($musicSelection, ['musicId'=>'none','musicStartSeconds'=>86400]);
check(shorts_selection($noMusic, $musicCatalog)['musicStartSeconds'] === 86400.0, 'valid explicit none offset not clipped');
$oldSelection = shorts_selection($musicSelection, $musicCatalog);
$oldRequest = $oldSelection; unset($oldRequest['candidateIds'], $oldRequest['musicStartSeconds']);
$oldRequest['candidateId'] = '2';
$oldPreview = ['status'=>'completed','request'=>$oldRequest];
check(shorts_body_matches($oldPreview, $oldSelection), 'legacy body missing offset matches zero');
unset($oldPreview['request']['musicVolume']);
check(shorts_body_matches($oldPreview, $oldSelection), 'legacy missing volume matches default 0.25');
foreach ([0, 0.5, 1, null, false, INF, NAN] as $volume) {
    $changedVolume = array_merge($oldSelection, ['musicVolume'=>$volume]);
    check(!shorts_body_matches($oldPreview, $changedVolume), 'changed or invalid volume rejects legacy body');
}
$invalidVolumePreview = $oldPreview; $invalidVolumePreview['request']['musicVolume'] = null;
check(!shorts_body_matches($invalidVolumePreview, $oldSelection), 'invalid frozen volume never matches');
$oldSelection['musicStartSeconds'] = 0.01;
check(!shorts_body_matches($oldPreview, $oldSelection), 'offset-only change rejects old body revision');
$oldRequest['musicStartSeconds'] = null; $oldPreview['request'] = $oldRequest;
check(!shorts_body_matches($oldPreview, $oldSelection), 'invalid frozen offset never matches');

$assetTrack = $musicTrack;
unset($assetTrack['durationSeconds']);
$assetTrack['file'] = 'licensed-sample.ogg';
$assetTrack['sha256'] = str_repeat('a', 64);
$assetTrack['licenseEvidence'] = 'license.txt';
$assetTrack['licenseEvidenceSha256'] = str_repeat('b', 64);
$musicFiles = [
    'fixture://music'=>['mode'=>0040700],
    'fixture://music/metadata.json'=>['mode'=>0100600,'data'=>json_encode(['tracks'=>[$assetTrack]])],
    'fixture://music/decode-report.json'=>['mode'=>0100600,'data'=>json_encode(['verified'=>[
        'cc0-test'=>['fileSha256'=>$assetTrack['sha256'],'durationSeconds'=>30.25,'decoder'=>'ffmpeg']]])],
    'fixture://music/licensed-sample.ogg'=>['mode'=>0100600,'data'=>'0123456789']
];
$musicEndpoint = preg_replace('/^require_once __DIR__ .*;$/m', '', $sources['shorts-music.php']);
$musicLibrary = str_replace("'/home/xn--9d0b27ilqohhkr7l/sermon-shorts-media/music'", "'fixture://music'", $queueLibrary);
$runMusic = function ($files, $login=true, $role='full', $method='GET', $id='cc0-test', $range=null)
    use ($sources, $memorySession, $musicLibrary, $musicEndpoint) {
    $session = $role === 'full' ? $memorySession : str_replace('admin_role|s:4:"full";', 'admin_role|s:6:"shorts";', $memorySession);
    $code = $sources['admin-auth.php'] . substr($sources['shorts-lib.php'],5) . substr($musicLibrary,5)
        . substr($sources['_memory_fs.php'],5) . '$testLogin=' . var_export($login,true) . ';$testExpired=false;' . $session
        . 'AdminMemoryFiles::$nodes=' . var_export($files,true) . ';'
        . 'register_shutdown_function(function(){echo "|UNLOCKED=".(session_status()!==PHP_SESSION_ACTIVE ? "yes":"no");});'
        . '$_SERVER=' . var_export(['REQUEST_METHOD'=>$method,'HTTP_RANGE'=>$range],true) . ';'
        . '$_GET=' . var_export(['id'=>$id],true) . ';' . substr($musicEndpoint,5);
    [$exit,$out,$err] = subprocess($code);
    check($exit === 0 && $err === '', 'music endpoint native execution ' . $err);
    check(!str_contains($out, '/home/') && !str_contains($out, 'fixture://'), 'music endpoint never leaks private paths');
    return $out;
};
foreach ([
    [false,'full','GET','cc0-test',null,401,null],
    [true,'full','GET','cc0-test',null,200,'0123456789|STATUS=200'],
    [true,'shorts','GET','cc0-test','bytes=2-5',206,'2345|STATUS=206'],
    [true,'full','GET','cc0-test','bytes=-3',206,'789|STATUS=206'],
    [true,'full','GET','cc0-test','bytes=7-',206,'789|STATUS=206'],
    [true,'full','HEAD','cc0-test',null,200,'|STATUS=200'],
    [true,'full','HEAD','cc0-test','bytes=2-5',206,'|STATUS=206'],
    [true,'full','POST','cc0-test',null,405,null],
    [true,'full','GET','../cc0-test',null,404,null],
    [true,'full','GET',[],null,404,null],
    [true,'full','GET',null,null,404,null],
    [true,'full','GET','none',null,404,null],
    [true,'full','GET','cc0-test','bytes=10-',416,null],
    [true,'full','GET','cc0-test','bytes=0-1,4-5',416,null]
] as [$login,$role,$method,$id,$range,$status,$expected]) {
    $out = $runMusic($musicFiles,$login,$role,$method,$id,$range);
    check(str_contains($out,'|STATUS='.$status), 'music auth/method/id/range ' . $status);
    if ($expected !== null) check(str_starts_with($out,$expected), 'music exact GET/HEAD range bytes');
    if ($login) check(str_contains($out,'|UNLOCKED=yes'), 'audio never retains authenticated session lock');
}
foreach (['root-link','metadata-link','report-link','file-link','missing','empty','traversal','extension','license','hash','duration'] as $scenario) {
    $files = $musicFiles; $track = $assetTrack;
    if ($scenario === 'root-link') $files['fixture://music']['mode'] = 0120777;
    if ($scenario === 'metadata-link') $files['fixture://music/metadata.json']['mode'] = 0120777;
    if ($scenario === 'report-link') $files['fixture://music/decode-report.json']['mode'] = 0120777;
    if ($scenario === 'file-link') $files['fixture://music/licensed-sample.ogg']['mode'] = 0120777;
    if ($scenario === 'missing') unset($files['fixture://music/licensed-sample.ogg']);
    if ($scenario === 'empty') $files['fixture://music/licensed-sample.ogg']['data'] = '';
    if ($scenario === 'traversal') $track['file'] = '../licensed-sample.ogg';
    if ($scenario === 'extension') $track['file'] = 'licensed-sample.php';
    if ($scenario === 'license') $track['license'] = 'unverified';
    if ($scenario === 'hash') $track['sha256'] = str_repeat('c',64);
    if ($scenario === 'duration') $files['fixture://music/decode-report.json']['data'] = '{"verified":{"cc0-test":{"fileSha256":"'.str_repeat('a',64).'","durationSeconds":0}}}';
    $files['fixture://music/metadata.json']['data'] = json_encode(['tracks'=>[$track]]);
    check(str_contains($runMusic($files),'|STATUS=404'), 'private catalog asset rejected: ' . $scenario);
}

// Generated music is not CC0: only the frozen provider/model/terms/receipt schema is accepted.
$aiRevision = str_repeat('a',32);
$aiId = 'ai-lyria-'.$aiRevision;
$aiEvidence = '<html>AI-generated receipt; provider terms apply; not CC0.</html>';
$aiTrack = ['id'=>$aiId,'label'=>'AI 연주곡','file'=>$aiId.'.wav','sha256'=>hash('sha256','0123456789'),
    'license'=>'LicenseRef-Google-Lyria','attributionRequired'=>false,'licenseUrl'=>'https://ai.google.dev/gemini-api/terms',
    'licenseEvidence'=>$aiId.'.license.html','licenseEvidenceSha256'=>hash('sha256',$aiEvidence),'durationSeconds'=>90,
    'provenance'=>['type'=>'ai-generated','provider'=>'openrouter','model'=>'google/lyria-3-pro-preview',
        'revision'=>$aiRevision,'promptSha256'=>str_repeat('b',64),
        'termsUrls'=>['https://openrouter.ai/terms','https://ai.google.dev/gemini-api/terms']]];
$aiCatalog = shorts_music_catalog([$musicTrack,$aiTrack]);
check(count($aiCatalog) === 3 && $aiCatalog[2]['provenance'] === $aiTrack['provenance']
    && $aiCatalog[2]['license'] !== 'CC0-1.0', 'generated provenance projected beside unchanged historical CC0');
check(shorts_selection(array_merge($musicSelection,['musicId'=>$aiId,'musicStartSeconds'=>8.125,'musicVolume'=>0.37]),$aiCatalog)['musicId'] === $aiId,
    'generated track selectable without altering user volume/start');
$aiCandidates = $candidates; $aiCandidates[0]['musicId'] = $aiId;
check(shorts_candidates($aiCandidates)[0]['musicId'] === $aiId,'saved generated candidate restores');
foreach ([null,false,[],'ai-lyria-anything','ai-lyria-'.str_repeat('A',32),$aiId.'/../x'] as $id) {
    check(!shorts_music_id($id),'generated id namespace narrowly validated');
}
foreach (['license','terms','provider','model','type','revision','prompt','extra','missing','evidence','evidence-hash','attribution'] as $case) {
    $invalid = $aiTrack;
    if ($case === 'license') $invalid['license'] = 'CC0-1.0';
    if ($case === 'terms') $invalid['provenance']['termsUrls'] = ['https://example.invalid'];
    if (in_array($case,['provider','model','type','revision'],true)) $invalid['provenance'][$case] = 'other';
    if ($case === 'prompt') $invalid['provenance']['promptSha256'] = 'invalid';
    if ($case === 'extra') $invalid['provenance']['untrusted'] = 'value';
    if ($case === 'missing') unset($invalid['provenance']);
    if ($case === 'evidence') $invalid['licenseEvidence'] = '../receipt.html';
    if ($case === 'evidence-hash') $invalid['licenseEvidenceSha256'] = 'bad';
    if ($case === 'attribution') $invalid['attributionRequired'] = true;
    check(count(shorts_music_catalog([$invalid])) === 1,'unverified generated catalogue rejected: '.$case);
}
$aiFiles = $musicFiles;
$aiFiles['fixture://music/metadata.json']['data'] = json_encode(['tracks'=>[$assetTrack,$aiTrack]]);
$aiFiles['fixture://music/decode-report.json']['data'] = json_encode(['verified'=>[
    $aiId=>['fileSha256'=>$aiTrack['sha256'],'durationSeconds'=>90,'decoder'=>'ffmpeg']]]);
$aiFiles['fixture://music/'.$aiId.'.wav'] = ['mode'=>0100600,'data'=>'0123456789'];
$aiFiles['fixture://music/'.$aiId.'.license.html'] = ['mode'=>0100600,'data'=>$aiEvidence];
check(str_contains($runMusic($aiFiles,true,'shorts','GET',$aiId,'bytes=2-5'),'2345|STATUS=206'),
    'generated verified WAV supports authenticated byte-range playback');
foreach (['receipt-missing','receipt-link','receipt-changed','audio-changed','decode-missing','decode-hash','decode-duration','wrong-file','wrong-model'] as $case) {
    $files = $aiFiles; $track = $aiTrack;
    if ($case === 'receipt-missing') unset($files['fixture://music/'.$aiId.'.license.html']);
    if ($case === 'receipt-link') $files['fixture://music/'.$aiId.'.license.html']['mode'] = 0120777;
    if ($case === 'receipt-changed') $files['fixture://music/'.$aiId.'.license.html']['data'] = 'changed';
    if ($case === 'audio-changed') $files['fixture://music/'.$aiId.'.wav']['data'] = 'changed';
    if ($case === 'decode-missing') unset($files['fixture://music/decode-report.json']);
    if ($case === 'decode-hash') $track['sha256'] = str_repeat('c',64);
    if ($case === 'decode-duration') $files['fixture://music/decode-report.json']['data'] = json_encode([
        'verified'=>[$aiId=>['fileSha256'=>$aiTrack['sha256'],'durationSeconds'=>301]]]);
    if ($case === 'wrong-file') $track['file'] = 'licensed-sample.ogg';
    if ($case === 'wrong-model') $track['provenance']['model'] = 'arbitrary';
    $files['fixture://music/metadata.json']['data'] = json_encode(['tracks'=>[$track]]);
    check(str_contains($runMusic($files,true,'full','GET',$aiId),'|STATUS=404'),'generated asset fails closed: '.$case);
}
echo "PASS Lyria music: exact provenance/id/license schema, historical CC0 retained, saved selection, authenticated ranges, evidence/audio hashes and native decode guards\n";

$musicNodes = $queueNodes;
$musicNodes['fixture://queue/capabilities.json']['data'] = json_encode(['aiConfigured'=>true,'music'=>[$musicTrack]]);
$musicPost = array_merge($musicSelection, ['action'=>'bodyPreview','id'=>$jobId,'csrf'=>'abc',
    'removeSilence'=>'true','captionsRevision'=>'0','musicStartSeconds'=>'8.125','musicVolume'=>'0.625']);
// The music dialog saves the project before requesting a body revision.
[$out,$musicNodes] = $runLifecycle($musicNodes,
    array_merge($fields,$musicPost,['action'=>'saveDraft']));
check(str_contains($out,'|STATUS=200'), 'music dialog saves offset before preview');
[$out,$musicNodes,$created] = $runLifecycle($musicNodes,$musicPost);
check(str_contains($out,'|STATUS=202'), 'offset body revision queued');
$musicBodyDir = $jobPath.'/body-previews/'.$created['revision'];
$frozen = json_decode($musicNodes[$musicBodyDir.'/request.json']['data'],true);
check($frozen['musicStartSeconds'] === 8.125, 'body request freezes exact music start');
check($frozen['musicVolume'] === 0.625, 'body request freezes exact music volume');
$persistedMusic = false;
foreach ($musicNodes as $path=>$node) {
    if (!str_ends_with($path, '/draft.json')) continue;
    $saved = json_decode($node['data'] ?? '',true);
    if (($saved['selection']['musicStartSeconds'] ?? null) === 8.125
        && ($saved['selection']['musicVolume'] ?? null) === 0.625) $persistedMusic = true;
}
check($persistedMusic, 'draft selection preserves exact music start');
$musicNodes[$musicBodyDir.'/status.json'] = ['mode'=>0100600,'data'=>json_encode([
    'revision'=>$created['revision'],'status'=>'completed','bodyDurationSeconds'=>12.375])];
$musicNodes[$musicBodyDir.'/preview.mp4'] = ['mode'=>0100600,'data'=>'BODY'];
[$out,,$bodyResult] = $runLifecycle($musicNodes,[],true,'full',[],['action'=>'bodyPreviewStatus','id'=>$jobId,'revision'=>$created['revision']]);
check($bodyResult['bodyDurationSeconds'] === 12.375 && $bodyResult['request']['musicStartSeconds'] === 8.125
    && $bodyResult['request']['musicVolume'] === 0.625,
    'completed body status advertises positive measured duration and exact offset');
foreach ([null, 0, -1, '12.375'] as $duration) {
    $invalidDurationNodes = $musicNodes;
    $invalidDurationNodes[$musicBodyDir.'/status.json']['data'] = json_encode([
        'revision'=>$created['revision'],'status'=>'completed','bodyDurationSeconds'=>$duration]);
    [$out,,$result] = $runLifecycle($invalidDurationNodes,[],true,'full',[],[
        'action'=>'bodyPreviewStatus','id'=>$jobId,'revision'=>$created['revision']]);
    check($result['bodyDurationSeconds'] === null, 'invalid measured body duration not advertised');
}
$musicFinal = array_merge($musicPost,['action'=>'finalize','bodyPreviewRevision'=>$created['revision']]);
[$out] = $runLifecycle($musicNodes,array_merge($musicFinal,['musicVolume'=>'0.25']));
check(str_contains($out,'|STATUS=409'), 'volume-only stale body finalization rejected');
[$out] = $runLifecycle($musicNodes,array_merge($musicFinal,['musicStartSeconds'=>'8.25']));
check(str_contains($out,'|STATUS=409'), 'offset-only stale body finalization rejected');
[$out,$finished] = $runLifecycle($musicNodes,$musicFinal);
check(str_contains($out,'|STATUS=202'), 'matching music offset finalization accepted');
$finalSnapshot = json_decode($finished[$jobPath.'/selection.json']['data'],true);
check($finalSnapshot['musicStartSeconds'] === 8.125, 'immutable final selection freezes music offset');
check($finalSnapshot['musicVolume'] === 0.625, 'immutable final selection freezes music volume');
foreach ([null, false, true, '', -0.001, 1.001, 'bad'] as $volume) {
    [$out] = $runLifecycle($musicNodes,array_merge($musicPost,['musicVolume'=>$volume]));
    check(str_contains($out,'|STATUS=422'), 'body endpoint rejects invalid volume');
    [$out] = $runLifecycle($musicNodes,array_merge($musicFinal,['musicVolume'=>$volume]));
    check(str_contains($out,'|STATUS=422'), 'final endpoint rejects invalid volume');
}
[$out] = $runLifecycle($finished,array_merge($musicFinal,['musicVolume'=>'0']));
check(str_contains($out,'|STATUS=409'), 'final selection cannot change frozen volume');
foreach ([0, 0.25, 1] as $volume) {
    [$out,$directVolumeNodes,$volumeSaved] = $runLifecycle($musicNodes,array_merge($fields,$musicPost,
        ['action'=>'saveDraft','musicVolume'=>(string)$volume]));
    check(str_contains($out,'|STATUS=200'), 'direct final volume persisted before submission');
    [$out,$directVolume] = $runLifecycle($directVolumeNodes,array_merge($musicPost,
        ['action'=>'finalizeDirect','musicVolume'=>'0.9','projectId'=>$volumeSaved['draft']['projectId'],
            'projectRevision'=>(string)$volumeSaved['draft']['projectRevision']]));
    check(str_contains($out,'|STATUS=202'), 'direct final accepts numeric volume endpoints');
    $directSnapshot = json_decode($directVolume[$jobPath.'/selection.json']['data'],true);
    check((float)$directSnapshot['musicVolume'] === (float)$volume,
        'direct final freezes persisted volume rather than conflicting client value');
}
foreach ([null, -1, 'bad', 86401, 30.25] as $offset) {
    [$out] = $runLifecycle($musicNodes,array_merge($musicPost,['musicStartSeconds'=>$offset]));
    check(str_contains($out,'|STATUS=422'), 'body endpoint rejects invalid music offset');
}
