export namespace main {
	
	export class AppInfo {
	    version: string;
	    projectRoot: string;
	    pythonPath: string;
	    encoder: string;
	    ffmpeg: boolean;
	    ready: boolean;
	
	    static createFrom(source: any = {}) {
	        return new AppInfo(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.version = source["version"];
	        this.projectRoot = source["projectRoot"];
	        this.pythonPath = source["pythonPath"];
	        this.encoder = source["encoder"];
	        this.ffmpeg = source["ffmpeg"];
	        this.ready = source["ready"];
	    }
	}
	export class TranscriptEdit {
	    index: number;
	    text: string;
	
	    static createFrom(source: any = {}) {
	        return new TranscriptEdit(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.index = source["index"];
	        this.text = source["text"];
	    }
	}

}

